"""Original SDK requests and Thor response bodies. No server or model required."""
import gzip
import hashlib
import json
from pathlib import Path
import tarfile


HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent


def records():
    archive = EVIDENCE / "serve-programmatic-business-20261113/original.tar.gz"
    rows = []
    with tarfile.open(archive) as tar:
        for name in ("function", "custom", "function-answer", "custom-answer", "custom-get"):
            spec = json.load(tar.extractfile(name + ".request.json"))
            rows.append(dict(name=name, action=spec["action"], body=spec["request"], id=spec["id"],
                             wire=tar.extractfile(name + ".wire").read().decode()))
    shell = EVIDENCE / "serve-program-shell-runtime-20261212/initial-wire.json.gz"
    wire = json.loads(gzip.decompress(shell.read_bytes()))["stored"]
    rows.append(dict(name="shell-get", action="retrieve", body=None,
                     id=json.loads(wire)["id"], wire=wire))
    return rows


def decode(row):
    if row["wire"].startswith("{"):
        return json.loads(row["wire"]), []
    events = [json.loads(line[5:]) for line in row["wire"].splitlines()
              if line.startswith("data: {")]
    assert events[-1]["type"] == "response.completed"
    return events[-1]["response"], events


def patch_items():
    raw = gzip.decompress((HERE / "patch-inputs.json.gz").read_bytes())
    ledger = json.loads((EVIDENCE / "serve-client-patch-20261126/program.json").read_bytes())["client"]
    assert hashlib.sha256(raw).hexdigest() == ledger["captures"]["inputs.json"]
    items = [v for v in json.loads(raw)["data"] if v["type"].startswith("apply_patch_call")]
    call, result = items
    for v in items:
        assert v["call_id"] == ledger["child"] and v["caller"]["caller_id"] == ledger["program"]
    assert result["status"] == "failed" and "ENOENT" in result["output"]
    return items


def check_originals(rows):
    data = {r["name"]: decode(r) for r in rows}
    for name, kind in (("function", "function_call"), ("custom", "custom_tool_call")):
        first, _ = data[name]
        parent, child = first["output"]
        assert parent["type"] == "program" and child["type"] == kind
        assert parent["call_id"] == child["caller"]["caller_id"] and child["namespace"] == "project"
        assert first["tools"][1]["tools"][0]["allowed_callers"] == ["programmatic"]
        result, message = data[name + "-answer"][0]["output"]
        assert result["type"] == "program_output" and result["call_id"] == parent["call_id"]
        answer = json.loads(message["content"][0]["text"])
        assert answer["citation"] == "[docs/MODEL.md:L1-L3]" and "Qwen3.8-Flash-Next" in answer["title"]
    assert data["function"][0]["tools"][1]["tools"][0]["output_schema"]["required"] == ["ok", "source"]
    saved, live = data["custom-get"][0], data["custom-answer"][0]
    assert saved["id"] == live["id"] and saved["output"][0] == live["output"][0]
    # This historical GET omitted empty logprobs. Verify each SDK against its own wire.
    saved_text, live_text = (d["output"][1]["content"][0] for d in (saved, live))
    assert saved_text == {k: v for k, v in live_text.items() if k != "logprobs"}
    assert "logprobs" not in saved_text and live_text["logprobs"] == []
    shell = data["shell-get"][0]["output"]
    parent, = [v["call_id"] for v in shell if v["type"] == "program"]
    assert [v["caller"]["caller_id"] for v in shell if v["type"] in ("shell_call", "shell_call_output")] == [parent] * 2
    return {r["name"]: {"id": data[r["name"]][0]["id"], "events": len(data[r["name"]][1]),
                        "wire_sha256": hashlib.sha256(r["wire"].encode()).hexdigest()} for r in rows}


if __name__ == "__main__":
    print(json.dumps({"cases": check_originals(records()), "patch": [i["type"] for i in patch_items()]}))
