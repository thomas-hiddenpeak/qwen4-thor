"""Verify the cancelled and failed Responses against original native HTTPS bytes."""
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def child(resource):
    item, = (i for i in resource["output"] if i["type"] == "code_interpreter_call")
    return item


def frames(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith("data: {")]


def verify():
    run, source, lease = (read(name) for name in ("execution.json", "source.json", "lease.json"))
    assert (run["status"], run["starts"], run["exit_code"], run["ports_free"]) == ("PASSED", 1, 0, True)
    assert run["before"] == run["after"] and len(run["after"]["hashes"]) == 6
    assert (run["after"]["desired"], run["after"]["publication"]) == ("STOPPED", 768)
    assert source["base_engine"] != run["engine"] == source["candidate_engine"]
    assert run["protocol_sources"] == source["inputs"] == 1148
    assert list(source["changed_protocol_inputs"]) == ["src/server/responses_python_execution.cpp"]
    assert lease["status"] == "COMPLETED" and lease["lease_inherited_by_child"] and lease["child_returncode"] == 0
    assert lease["nvml_session"]["status"] == "OK" and lease["nvml_session"]["worker_reaped"]
    clock = source["lease"]
    elapsed = datetime.fromisoformat(clock["released"]) - datetime.fromisoformat(clock["acquired"])
    assert 0 < clock["seconds"] < 480 and abs(elapsed.total_seconds() - clock["seconds"]) < .01
    baseline = (HERE / "initial-regression.txt").read_text()
    cpu = (HERE / "cpu.txt").read_text()
    assert "2 tests, 0 passed, 2 failed" in baseline and "12 tests, 12 passed, 0 failed" in cpu
    for name in ("cancel_keeps_unfinished_item", "missing_workspace_preserves_failure"):
        case = "responses_direct_python_" + name
        assert "[FAIL] " + case in baseline and "[PASS] " + case in cpu

    biz = run["business"]
    packet = json.loads(gzip.decompress((HERE / "wire.json.gz").read_bytes()))
    assert set(packet) == set(biz["requests"]) == {
        "running", "cancel", "live", "original", "replay", "files", "delete", "absent",
        "missing-live", "missing-stored", "exception"}
    for name, body in packet.items():
        obs = biz["requests"][name]
        assert obs["status"] == (404 if name == "absent" else 200)
        assert hashlib.sha256(body.encode()).hexdigest() == obs["sha256"]
    stored = {k: json.loads(v) for k, v in packet.items() if k not in {"live", "missing-live", "replay"}}
    assert stored["original"] == stored["cancel"]
    for key, status, working in [("running", "in_progress", "interpreting"), ("cancel", "cancelled", "incomplete")]:
        response = stored[key]
        item = child(response)
        assert (response["id"], response["status"], response["error"]) == (biz["response"], status, None)
        assert (item["id"], item["container_id"], item["status"], item["outputs"]) == (
            biz["child"], biz["container"], working, None)
        assert item["code"] == child(stored["original"])["code"] and "/mnt/data/direct.txt" in item["code"]
    live, missing = (frames(packet[name]) for name in ("live", "missing-live"))
    for sequence in (live, missing):
        assert [e["sequence_number"] for e in sequence] == list(range(len(sequence)))
        kinds = [e["type"] for e in sequence]
        assert kinds.count("response.code_interpreter_call.interpreting") == 1
        assert "response.code_interpreter_call.completed" not in kinds and "response.output_item.done" not in kinds
    assert live[-1]["item_id"] == biz["child"] and live[-1]["type"].endswith(".interpreting")
    assert frames(packet["replay"]) == live[biz["cursor"] + 1:]
    assert stored["files"]["data"] == [] and stored["delete"]["deleted"] is True
    assert stored["delete"]["id"] == biz["container"] and stored["absent"]["error"]["code"] == "object_not_found"
    failed = stored["missing-stored"]
    assert (missing[-1]["type"], missing[-1]["response"]) == ("response.failed", failed)
    assert failed["id"] == biz["missing"] and failed["status"] == "failed"
    assert (failed["error"]["code"], failed["error"]["type"]) == ("server_error", stored["absent"]["error"]["code"])
    call = child(failed)
    assert (call["status"], call["outputs"], call["container_id"]) == ("incomplete", None, biz["container"])
    actual = stored["exception"]
    assert actual["id"] == biz["exception"] and actual["status"] == "completed"
    executed = child(actual)
    assert executed["status"] == "failed" and executed["container_id"] != biz["container"]
    log, = executed["outputs"]
    assert log["type"] == "logs" and "ZeroDivisionError" in log["logs"]

    sdks = read("sdk.json")
    assert set(sdks) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                         "node-6.34.0", "node-7.47.0"}
    for name, receipt in sdks.items():
        assert name.endswith("-" + receipt["version"])
        assert (receipt["response"], receipt["child"], receipt["cursor"], receipt["replay_frames"]) == (
            biz["response"], biz["child"], biz["cursor"], len(frames(packet["replay"])))
    print("Direct Python cancellation, missing workspace, committed exception and six SDK readers verified.")


if __name__ == "__main__":
    verify()
