"""Thor host exercise of the real file read and client handoff. No sockets."""
import asyncio
from contextlib import AsyncExitStack, contextmanager
from copy import deepcopy
import ctypes
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup

ISSUED = ROOT / "docs/evidence/serve-project-async-20261220/observation.json.gz"
FAULTS = ("failed", "incomplete", "phase", "same", "malformed")


@contextmanager
def watch(record):
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    assert fd >= 0
    try:
        # Two event types prevent multiple reads coalescing into one open.
        assert libc.inotify_add_watch(fd, os.fsencode(record), 0x20 | 0x10) >= 0

        def events():
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                return []
            assert len(data) % 16 == 0
            return [int.from_bytes(data[i+4:i+8], "little") for i in range(0, len(data), 16)]
        yield events
    finally:
        os.close(fd)


def sample(beta, structured, fault):
    rec = RecordedResponses()
    if structured:
        rec.structured()
        data = json.loads(gzip.decompress(ISSUED.read_bytes()))["result"]
        op = data["operations"]["beta" if beta else "ordinary"]
        rec.options.update({k: op["intent"][k] for k in ("record", "sha256")})
        # The rev794 capture retained the public projections. Keep the
        # envelope and capabilities of the complete rev792 fixture.
        rec.call.update(data["snapshots"][op["claim"]["response_id"]])
        rec.answer.update(data["snapshots"][op["answer-id"]["id"]])
    rows = [deepcopy(event) for event in rec.events()]
    last = rows[-1]["response"]
    if fault in ("failed", "incomplete"):
        rows[-1]["type"] = "response." + fault
        last.update(status=fault, completed_at=None)
        if fault == "failed":
            last.update(error=dict(code="server_error", message="fixture"))
        else:
            last.update(incomplete_details=dict(reason="max_output_tokens"))
    elif fault == "phase":
        last["output"][0]["phase"] = "commentary"
    elif fault == "malformed":
        last["output"][0]["id"] = "msg_other"
    rows.append(dict(type="error", sequence_number=9, code="server_error", message="fixture"))
    return dict(call=rec.call, answer=rec.answer, events=rows, caps=rec.caps,
                settings=dict(rec.options, beta=beta, structured=structured))


async def python_peer(f, asynchronous):
    import openai
    if openai.__version__.startswith("3."):
        import httpx2 as httpx
    else:
        import httpx

    calls = []

    def handle(req):
        assert req.url.host == "q4t.invalid" and req.headers["x-stainless-retry-count"] == "0"
        assert req.url.query == (b"beta=true" if f["settings"]["beta"] else b"")
        if req.method == "GET":
            assert f["turn"] == "resume" and req.url.path == "/v1/responses/" + f["answer"]["id"]
            calls.append("get")
            return httpx.Response(200, json=f["answer"])
        assert f["turn"] == "start" and req.method == "POST" and req.url.path == "/v1/responses"
        body = json.loads(req.content)
        info = body["metadata"]
        assert not body.get("q4t_replay_only")
        assert req.headers["Idempotency-Key"] == info["job"] + "-" + info["turn"]
        calls.append(info["turn"])
        if not body["stream"]:
            return httpx.Response(200, json=dict(f["call"], metadata=info))
        assert body["input"][0]["call_id"] == f["call"]["output"][0]["call_id"]
        if f["settings"]["structured"]:
            assert body["text"]["format"]["schema"] == body["tools"][0]["output_schema"]
        for row in f["events"]:
            if "response" in row:
                row["response"]["metadata"] = info
        wire = "".join("data: " + json.dumps(row) + "\n\n" for row in f["events"])
        return httpx.Response(200, content=wire.encode(), headers={"content-type": "text/event-stream"})

    async with AsyncExitStack() as stack:
        options = dict(transport=httpx.MockTransport(handle), trust_env=False)
        if asynchronous:
            http = await stack.enter_async_context(httpx.AsyncClient(**options))
            sdk = openai.AsyncOpenAI
        else:
            http = stack.enter_context(httpx.Client(**options))
            sdk = openai.OpenAI
        client = sdk(api_key="sample-credential", base_url="https://q4t.invalid/v1", http_client=http)
        job = lookup.ResponsesReleaseLookup(f["directory"], client, **f["settings"])

        async def invoke():
            if asynchronous:
                return await getattr(job, f["turn"] + "_async")(capabilities=f["caps"])
            return getattr(job, f["turn"])(capabilities=f["caps"])
        try:
            proof = await invoke()
            assert f["turn"] == "resume" and proof == await invoke()
            result = proof["publication_revision"]
        except Exception as error:
            result = lookup.release_lookup_error_code(error)
            if result is None:
                raise
        return dict(result=result, methods=calls, version=openai.__version__)


async def pair(node, asynchronous, beta, structured, fault, node_first):
    f = sample(beta, structured, fault)
    trace = {}
    with tempfile.TemporaryDirectory(dir=ROOT / ".q4t-work") as tmp, watch(f["settings"]["record"]) as poll:
        op = Path(tmp) / "operation"
        f["directory"] = str(op)
        for turn in ("start", "resume"):
            f["turn"] = turn
            if turn == "resume":
                saved = lookup._load(op / "result")
                f["answer"]["metadata"] = saved["answer"]["body"]["metadata"]
            if node_first == (turn == "start"):
                wire = subprocess.run(["node", HERE / "peer.mjs", node], input=json.dumps(f),
                                      stdout=subprocess.PIPE, text=True, check=True, timeout=20)
                step = json.loads(wire.stdout)
            else:
                step = await python_peer(f, asynchronous)
            reads = poll()
            assert reads == ([32, 16] if turn == "start" else []), (reads, step)
            assert step["methods"] == (["call", "answer"] if turn == "start" else ["get"]), step
            assert lookup._load(op / "answer-id")["id"] == f["answer"]["id"]
            files = [(op / name).read_bytes() for name in ("claim", "result", "answer-id", "answer-events")]
            if turn == "start":
                initial = files
            else:
                assert files == initial
            final = (op / "final").exists()
            if final:
                proof = lookup._load(op / "final")["answer"]
                assert proof["response_id"] == f["answer"]["id"]
                assert proof["call_id"] == f["call"]["output"][0]["call_id"]
                assert proof["sha256"] == f["settings"]["sha256"]
            trace[turn] = dict(step, reads=reads, final=final, history=(op / "answer-tip").exists())
        return trace


async def exercise(index, node):
    groups = {}
    for beta in (False, True):
        for asynchronous in (False, True):
            node_first = bool(index % 2) != asynchronous
            structured = bool(index // 2) != beta
            mode = ["sync", "async"][asynchronous]
            direction = "node-" + mode if node_first else mode + "-node"
            key = "/".join((direction, "beta" if beta else "ordinary", "json" if structured else "text"))
            groups[key] = {k: await pair(node, asynchronous, beta, structured, k, node_first) for k in FAULTS}
    print(json.dumps(groups))


def collect(plan, out):
    sdks = json.loads(plan.read_bytes())
    results = {}
    for i, name in enumerate(("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1")):
        node = ("node-6.34.0", "node-7.47.0")[i % 2]
        child = subprocess.run([sdks[name], "-IB", __file__, "--run", str(i), sdks[node]],
                               stdout=subprocess.PIPE, text=True, check=True, timeout=120)
        results[name] = json.loads(child.stdout)
        print(name, node, len(results[name]) * len(FAULTS), flush=True)
    out.write_text(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1] == "--run":
        asyncio.run(exercise(int(sys.argv[2]), sys.argv[3]))
    else:
        collect(*map(Path, sys.argv[1:]))
