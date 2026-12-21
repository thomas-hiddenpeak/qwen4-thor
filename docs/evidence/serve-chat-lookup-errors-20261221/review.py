"""Reproduce the review cases and retry one valid original-key lookup."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from matrix import ROOT, lookup, python_peer, sample, watch


async def scenario(node, structured, fault):
    rec = sample(structured, "usage" if fault == "late" else "empty")
    good = rec.wire["tool-lookup"]
    if fault == "late":
        bad = good + 'data: {"error":{"message":"late"}}\r\n\r\n'
    else:
        first = json.loads(good.splitlines()[0][6:])
        bad = good.replace(first[fault], "unrelated")
    assert good != bad
    with tempfile.TemporaryDirectory(dir=ROOT / ".q4t-work") as tmp, watch(rec.options["record"]) as poll:
        op = Path(tmp) / "operation"
        packet = dict(directory=str(op), settings=rec.options, caps=rec.caps, turn="start",
                      wire=rec.wire, requests=rec.requests)
        wire = subprocess.run(["node", HERE / "peer.mjs", node], input=json.dumps(packet),
                              stdout=subprocess.PIPE, text=True, check=True, timeout=20)
        intent = lookup._load(op / "intent")
        key = intent["call"]["key"]
        start = json.loads(wire.stdout)
        assert start["methods"] == [["tool-first", key]] and start["result"] == "lookup_remote"
        assert not poll() and not (op / "claim").exists()
        initial = (op / "received").read_bytes()
        rows = [start["version"]]
        for raw in (bad, good):
            rec.wire["tool-lookup"] = raw
            step = await python_peer(rec, op, "resume", True)
            assert lookup._load(op / "intent") == intent
            assert all(k == (key if name == "tool-lookup" else intent["answer_key"])
                       for name, k in step["methods"])
            step["methods"] = [name for name, _ in step["methods"]]
            rows.append(dict(step, reads=poll(), unchanged=(op / "received").read_bytes() == initial,
                             claim=(op / "claim").exists(), final=(op / "final").exists()))
        return rows


async def exercise(node):
    output = {f"{fmt}/{fault}": await scenario(node, fmt == "json", fault)
              for fmt in ("text", "json") for fault in ("id", "model", "late")}
    print(json.dumps(output))


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1] == "--run":
        asyncio.run(exercise(sys.argv[2]))
    else:
        sdks = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for py, node in (("2.8.1", "6.34.0"), ("3.55.1", "7.47.0")):
            cmd = [sdks["python-" + py], "-IB", __file__, "--run", sdks["node-" + node]]
            results[py] = json.loads(subprocess.check_output(cmd, timeout=60))
        print(json.dumps(results, sort_keys=True))
