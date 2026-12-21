"""Check the stored transcript and replay locally. Optional SDKs use memory transports."""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TURN = HERE.parent / "serve-chat-stored-turn-wire-20261221"
sys.path[:0] = [str(ROOT), str(TURN)]
import cases
from tools.examples.test_response_project_receipt import ChatReleaseTests, lookup

PYTHON = ("2.8.1", "2.33.0", "3.42.1", "3.55.1")
NODE = ("6.34.0", "7.47.0")
BUSY = 'data: {"error":{"message":"busy","code":"busy","param":null,"type":"server_error"}}'
MISSING = [0, "stored Chat needs original input or history ID"]
MISMATCH = [4, "stored Chat input mismatch"]
NORMAL = {
    "real": [4, "stop"],
    "new-history": [3, "stored Chat history changed"],
    "result": MISMATCH,
    "args": MISMATCH,
    "refusal": MISMATCH,
    "order": MISMATCH,
    "calls-0-0-2": [3, "tool_calls"],
    "pinned-tool": [3, "tool_calls"],
    "no-input-tool": MISSING,
}
ANSWERS = {
    "ok": [792, 792, 3],
    "refused": ["lookup_refused", "lookup_unresolved", 4],
    "blank": ["lookup_refused", "lookup_unresolved", 4],
    "wrong": ["lookup_mismatch", "lookup_unresolved", 4],
    "lost": ["ConnectionResetError", 792, 4],
    "tamper": [792, "lookup_invalid", 3],
    "missing": [792, "lookup_unresolved", 3],
    "differentID": [792, "lookup_unresolved", 4],
}


def prefixes():
    src = cases.fixtures()
    requests, expected = {}, {}
    for name, normal in NORMAL.items():
        row = src[name]
        row["request"]["stream"] = True
        obj = json.loads(row["wire"][0])
        msg = obj["choices"][0]["message"]
        frame = {k: obj[k] for k in ("id", "model", "created")}
        frame["object"] = "chat.completion.chunk"
        for kind in ("ok", "refused", "double"):
            delta = {"role": "assistant"}
            if kind == "refused":
                delta["refusal"] = "blocked"
                result = [1, "stored Chat conflicts with received stream"]
            else:
                if msg.get("content"):
                    delta["content"] = msg["content"][:2]
                else:
                    delta["tool_calls"] = [dict(index=0, **msg["tool_calls"][0])]
                result = normal if kind == "ok" else [0, "SSE event after Chat error"]
            chunk = dict(frame, choices=[dict(delta=delta, index=0, finish_reason=None)])
            frames = ["data: " + json.dumps(chunk), BUSY]
            if kind == "double":
                frames.append(BUSY)
            wire = "\r\n\r\n".join(frames + ["data: [DONE]", ""])
            key = name + "/" + kind
            requests[key] = dict(row, prefix=wire)
            expected[key] = MISSING if name == "no-input-tool" else result
    return requests, expected


def replay(readers, schema, work):
    payload, expected = prefixes()
    names = {"python-standalone"}
    names.update(f"python-{v}-{m}" for v in PYTHON for m in ("sync", "async"))
    names.update(f"node-{v}-async" for v in NODE)
    saved = json.loads(gzip.decompress((HERE / "results.json.gz").read_bytes()))
    assert saved == {k: expected for k in names}
    drivers = [
        ("read.py", "options = dict(page_size",
         'options = dict(received_sse=row["prefix"].encode(), page_size'),
        ("read.mjs", "pageSize: row.size",
         "receivedSse: Buffer.from(row.prefix), pageSize: row.size"),
    ]
    for filename, old, new in drivers:
        original = (TURN / filename).read_text()
        assert original.count(old) == 1
        (work / filename).write_text(original.replace(old, new))

    commands = {"python": [sys.executable, "-IB", work / "read.py", ROOT]}
    if readers:
        tools = json.loads(readers.read_bytes())
        assert set(tools) == {"python-" + v for v in PYTHON} | {"node-" + v for v in NODE}
        site = subprocess.check_output([
            schema, "-IB", "-c", 'import sysconfig; print(sysconfig.get_path("purelib"))'
        ], text=True).strip()
        for name, path in tools.items():
            if name.startswith("node-"):
                commands[name] = ["node", work / "read.mjs", ROOT, path]
            else:
                commands[name] = [path, "-IB", work / "read.py", ROOT, site]
    actual = {}
    for key, cmd in commands.items():
        result = subprocess.check_output(cmd, cwd=ROOT, text=True, timeout=55, input=json.dumps(payload))
        for mode, rows in json.loads(result)[key].items():
            name = key + "-" + mode
            assert name not in actual
            actual[name] = rows
    assert actual == (saved if readers else {"python-standalone": expected})
    return len(actual) * len(expected)


def query(structured, fault):
    fixture = ChatReleaseTests()
    try:
        fixture.setUp()
        client = fixture.client
        if structured:
            client.structured()
        chunks = client.wire["tool-first"].split("\r\n\r\n")
        error = 'data: {"error":{"message":"busy","code":"busy","type":"server_error","param":null}}'
        client.wire["tool-first"] = "\r\n\r\n".join(chunks[:2] + [error, "", ""])

        def turn(action):
            job = fixture.job(structured=structured)
            try:
                return getattr(job, action)(capabilities=fixture.caps)["publication_revision"]
            except Exception as exc:
                return lookup.release_lookup_error_code(exc) or type(exc).__name__

        assert turn("start") == "lookup_remote" and not fixture.read.call_count
        wire = json.loads(client.wire["answer-first"])
        msg = wire["choices"][0]["message"]
        if fault in ("refused", "blank"):
            msg.update(content=None, refusal="declined" if fault == "refused" else "")
        elif fault == "wrong":
            msg["content"] = '{"publication_revision": 793}' if structured else "793"
        elif fault == "lost":
            client.interrupt = "answer-first"
        elif fault == "differentID":
            wire["id"] = "chatcmpl-auto-" + "a" * 32
        client.wire["answer-first"] = json.dumps(wire)
        answer = turn("resume")
        client.interrupt = None
        if fault == "tamper":
            (fixture.root / "final").write_bytes(b"{")
        elif fault == "missing":
            (fixture.root / "answer-history").unlink()
        elif fault == "differentID":
            (fixture.root / "final").unlink()
        final = turn("resume")
        calls = [name for name, key in client.calls]
        assert fixture.read.call_count == 1
        assert calls[:3] == ["tool-first", "tool-lookup", "answer-first"]
        assert calls[3:] in ([], ["answer-lookup"])
        assert client.calls[0][1] == client.calls[1][1]
        if len(calls) == 4:
            assert client.calls[2][1] == client.calls[3][1]
        return [answer, final, len(calls)]
    finally:
        fixture.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-map", type=Path)
    parser.add_argument("--schema-python", type=Path)
    args = parser.parse_args()
    assert __debug__ and bool(args.sdk_map) == bool(args.schema_python)
    base = ROOT / ".q4t-work"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        count = replay(args.sdk_map, args.schema_python, Path(tmp))
    proof = json.loads((HERE / "answer.json").read_bytes())
    assert set(proof) == {"text", "schema"}
    for mode, saved in proof.items():
        assert saved == ANSWERS
        for fault, expected in saved.items():
            assert query(mode == "schema", fault) == expected, (mode, fault)
    print(f"297 recorded turns, {count} replayed, 16 project paths replayed")


if __name__ == "__main__":
    main()
