"""Thor host exercise of the real file read and client handoff. No sockets."""
import asyncio
from contextlib import contextmanager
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
from tools.examples.test_response_project_receipt import RecordedChat, lookup

ISSUED = ROOT / "docs/evidence/serve-chat-project-async-20261220/observation.json.gz"
FAULTS = ("empty", "split", "usage", "conflict", "repeat", "mixed", "late")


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


def sample(structured, fault):
    rec = RecordedChat()
    if structured:
        data = json.loads(gzip.decompress(ISSUED.read_bytes()))["result"]
        op = data["operations"]["typed"]
        rec.options.update({k: op["intent"][k] for k in ("record", "sha256")})
        # Replay captured tool bytes and wrap the retained public answer.
        for step in ("first", "lookup"):
            rec.wire["tool-" + step] = op["events"]
            rec.wire["answer-" + step] = json.dumps(dict(
                data["replies"][op["completion"]], object="chat.completion"))
            for name, body in (("tool", op["intent"]["call"]["body"]), ("answer", op["result"]["body"])):
                rec.requests[name + "-" + step]["body"] = json.dumps(
                    body if step == "first" else dict(body, q4t_replay_only=True))
    rec.options["structured"] = structured
    frames = rec.wire["tool-first"].split("\r\n\r\n")[:-1]
    assert frames[-1] == "data: [DONE]"
    cut = {"empty": 0, "usage": len(frames)-1, "late": len(frames)}.get(fault, 2)
    error = dict(error=dict(message="fixture service detail", code="lookup_refused",
                            type="server_error", param=None))
    if fault == "mixed":
        error["choices"] = []
    prefix = "".join(row + "\r\n\r\n" for row in frames[:cut])
    rec.wire["tool-first"] = prefix + "data: " + json.dumps(error) + "\r\n\r\ndata: [DONE]\r\n\r\n"
    if fault == "conflict":
        assert '"id":"call_' in rec.wire["tool-lookup"]
        rec.wire["tool-lookup"] = rec.wire["tool-lookup"].replace('"id":"call_', '"id":"call_other_')
    if fault == "repeat":
        rec.wire["tool-lookup"] = rec.wire["tool-first"]
    return rec


async def python_peer(rec, op, turn, asynchronous):
    import openai
    if openai.__version__.startswith("3."):
        import httpx2 as httpx
    else:
        import httpx

    def handle(req):
        assert str(req.url) == "https://q4t.invalid/v1/chat/completions" and req.method == "POST"
        assert req.headers["x-stainless-retry-count"] == "0"
        body = json.loads(req.content)
        name = ("tool" if body["stream"] else "answer") + (
            "-lookup" if body.get("q4t_replay_only") else "-first")
        assert body == json.loads(rec.requests[name]["body"])
        rec.calls.append((name, req.headers["idempotency-key"]))
        return httpx.Response(200, headers={"Content-Type": rec.requests[name]["headers"]["content-type"]},
                              content=rec.wire[name].encode())

    rec.calls.clear()
    try:
        if asynchronous:
            http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
            async with openai.AsyncOpenAI(base_url=rec.api.base, api_key="fixture", http_client=http) as api:
                job = lookup.ChatReleaseLookup(op, api, **rec.options)
                proof = await getattr(job, turn + "_async")(capabilities=rec.caps)
                assert await job.resume_async(capabilities=rec.caps) == proof
        else:
            job = lookup.ChatReleaseLookup(op, rec.api, **rec.options)
            proof = getattr(job, turn)(capabilities=rec.caps)
            assert job.resume(capabilities=rec.caps) == proof
        result = proof["publication_revision"]
    except Exception as error:
        result = lookup.release_lookup_error_code(error)
        if result is None:
            raise
    return dict(result=result, methods=list(rec.calls),
                version=openai.__version__ if asynchronous else "ChatClient")


async def pair(node, asynchronous, structured, fault, node_first):
    rec = sample(structured, fault)
    trace = {}
    with tempfile.TemporaryDirectory(dir=ROOT / ".q4t-work") as tmp, watch(rec.options["record"]) as poll:
        op = Path(tmp) / "operation"
        for turn in ("start", "resume"):
            if node_first == (turn == "start"):
                request = dict(directory=str(op), settings=rec.options, caps=rec.caps, turn=turn,
                               wire=rec.wire, requests=rec.requests)
                wire = subprocess.run(["node", HERE / "peer.mjs", node], input=json.dumps(request),
                                      stdout=subprocess.PIPE, text=True, check=True, timeout=20)
                step = json.loads(wire.stdout)
            else:
                step = await python_peer(rec, op, turn, asynchronous)
            reads = poll()
            intent = lookup._load(op / "intent")
            assert all(key == (intent["call"]["key"] if name.startswith("tool") else intent["answer_key"])
                       for name, key in step["methods"])
            step["methods"] = [name for name, key in step["methods"]]
            if turn == "start":
                initial = (op / "received").read_bytes()
                saved = intent
            assert saved == intent
            final = (op / "final").exists()
            if final:
                proof = lookup._load(op / "final")["answer"]
                assert proof["sha256"] == rec.options["sha256"]
                assert proof["call_id"] == json.loads(rec.requests["answer-first"]["body"])["messages"][-2]["tool_call_id"]
            trace[turn] = dict(step, reads=reads, final=final, claim=(op / "claim").exists(),
                               unchanged=(op / "received").read_bytes() == initial)
        return trace


async def exercise(index, node):
    groups = {}
    for structured in (False, True):
        for asynchronous in (False, True):
            node_first = bool(index // 2) != asynchronous
            mode = ["sync", "async"][asynchronous]
            direction = "node-" + mode if node_first else mode + "-node"
            key = "/".join((direction, "json" if structured else "text"))
            groups[key] = {k: await pair(node, asynchronous, structured, k, node_first) for k in FAULTS}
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
