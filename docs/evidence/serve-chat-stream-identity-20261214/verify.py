"""L1 tool-stream checks against two immutable HTTP bodies. No requests."""
from dataclasses import asdict
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = HERE.parent / "serve-tool-stream-20261108/business-01"
JS = Path("tools/examples/js/chat_client.mjs")
sys.path.insert(0, str(ROOT))
from tools.examples import chat_client


def plans(wire):
    try:
        turn = chat_client.read_sse(io.BytesIO(wire.encode()))
        calls = chat_client.prepare_tool_calls(turn, {"read_project_record": lambda args: None})
        return [asdict(call) for call in calls]
    except chat_client.ProtocolError:
        return "ProtocolError"


def cases():
    wires, expected, old = {}, {}, {}
    for name, count in (("tool", 18), ("parallel", 36)):
        wire = (RAW / (name + ".wire")).read_bytes().decode()
        assert wire.count("data: {") == count
        batch = plans(wire)
        paths = ["docs/MODEL.md"] + (["docs/ARCHITECTURE.md"] if name == "parallel" else [])
        assert [call["arguments"]["path"] for call in batch] == paths
        wires[name] = wire
        expected[name] = old[name] = batch
        # Insert one extra continuation before the finish, leaving every original
        # argument byte intact. A bad second call must invalidate the whole batch.
        chunks = wire.split("\r\n\r\n")
        frame = json.loads(chunks[-4].removeprefix("data: "))
        choice = frame["choices"][0]
        assert choice["finish_reason"] == "tool_calls"
        choice["finish_reason"] = None
        for index, call in enumerate(batch):
            for label, update in {
                "repeat": {"type": "function", "id": call["call_id"]},
                "clear-id": {"id": None}, "clear-type": {"type": None},
                "clear-payload": {"function": None}, "null-item": None,
                "change-id": {"id": "other"}, "change-type": {"type": "custom"},
            }.items():
                key = f"{name}-{index}-{label}"
                item = None if update is None else {"index": index, **update}
                choice["delta"] = {"tool_calls": [item]}
                extra = "data: " + json.dumps(frame)
                wires[key] = "\r\n\r\n".join(chunks[:-4] + [extra] + chunks[-4:])
                expected[key] = batch if label == "repeat" else "ProtocolError"
                old[key] = ("TypeError" if item is None else
                            "ProtocolError" if label.startswith("change-") else batch)
    return wires, expected, old


def replay(wires, reader, *sdk):
    output = subprocess.check_output(
        ["node", HERE / "replay.mjs", reader, *sdk], cwd=ROOT,
        input=json.dumps(wires).encode(), timeout=30)
    return json.loads(output)


def verify():
    wires, expected, old = cases()
    records = json.loads((HERE / "observations.json").read_bytes())
    assert {key: plans(value) for key, value in wires.items()} == expected
    assert replay(wires, ROOT / JS) == expected
    pair = HERE.parent / "serve-inference-contract-release-20261214/registration"
    previous = HERE.parent / "serve-history-alias-projection-20261214"
    hashes = {
        "rev782": json.loads((pair / "packaged-readers.json").read_bytes())["clients"][str(JS)],
        "pr548": json.loads((previous / "host.json").read_bytes())["source_files"][str(JS)],
        "candidate": sha256((ROOT / JS).read_bytes()).hexdigest(),
    }
    assert len(set(hashes.values())) == 3 and records["readers"] == hashes
    assert records["plans"] == {key: expected[key] for key in ("tool", "parallel")}
    for group, versions, result in (("before", {"rev782", "pr548"}, old),
                                    ("sdk", {"6.34.0", "7.47.0"}, expected)):
        assert set(records[group]) == versions
        for row in records[group].values():
            assert {key: records["plans"].get(v, v) for key, v in row.items()} == result
    if sys.argv[1:]:
        directory, version = sys.argv[1:]
        assert version in records["sdk"]
        assert replay(wires, ROOT / JS, directory, version) == expected
    assert sum(v == "ProtocolError" for v in expected.values()) == 18
    print("Two recorded streams, 5 accepted cases, 18 rejected, both Node SDKs and Python.")


if __name__ == "__main__":
    verify()
