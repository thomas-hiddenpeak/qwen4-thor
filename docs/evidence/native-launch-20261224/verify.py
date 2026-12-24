"""Check the targeted launch and lock observations for #1542."""
import hashlib
import json
from pathlib import Path


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def lease(row, failed=False):
    assert row["status"] == ("COMMAND_FAILED" if failed else "COMPLETED")
    assert row["child_returncode"] == int(failed)
    assert row["released"] and row["compute_backend"] == "nvml"
    assert row["lease_inherited_by_child"] and not row["performance_acceptance"]
    monitor = row["nvml_session"]
    assert monitor["worker_reaped"] and monitor["worker_returncode"] == 0
    assert monitor["status"] == "OK"
    assert monitor["queries"] == monitor["completed_queries"] > 0


def business(row):
    assert row["state"] == row["desired"] == "STOPPED"
    assert row["exit_code"] == 0 and row["stop_durable"] and row["cleanup_confirmed"]
    assert row["roles_exited"] and row["port_closed"] and row["duplicate_refused"]
    assert row["generations"] == {"controller": 1, "model": 1}
    assert not any(row["python_mapped"].values())
    assets = row["finalized"]
    assert assets["status"] == "PASS" and assets["finalized"]
    assert assets["allocated"] == assets["consumed"] == assets["freed"] == 1606
    assert assets["handed_live"] == assets["release_unknown"] == 0
    quota = row["server_destroyed"]
    assert not quota["poisoned"] and quota["entries"] == 0
    for label in ("charged", "live", "pending", "unknown"):
        assert quota[label + "_bytes"] == 0
    return [(r["name"], r["code"]) for r in row["requests"]]


checks = read("checks.json")
source = Path(__file__).resolve().parents[1] / "native-grammar-20261224" / "startup.json"
assert checks["base"] == "135ec42706959716712847745cf619d46c411c38"
assert hashlib.sha256(source.read_bytes()).hexdigest() == checks["source_failure"]
old = json.loads(source.read_bytes())
assert old["issue"] == 1542 and old["requests"] == [] and old["exit_code"] == 1
assert old["idle"]["generations"] == {"controller": 0, "model": 0}
assert old["idle"]["desired"] == old["idle"]["state"] == "STOPPED"
assert "service busy or transitioning" in old["message"]
lease(old["lease"], failed=True)
assert not checks["interpreter_shim_called"]
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
for stage, expected in (("contracts", 31), ("gateway", 21)):
    assert len(checks["hosts"][stage]) == expected
    assert checks["first_attempt"][stage]["last"] == [
        "Native service command failed. Guardian terminated unexpectedly, check status",
        "unexpected CLI exit"]
    assert set(checks["first_attempt"][stage]["passed"]) <= set(checks["hosts"][stage])
assert {"startup reservation, reader drain and stop exclusion",
        "lease, lock, cold refusal and startup stop",
        "daemon, single instance and telemetry loss",
        "running device fault cleanup without replacement",
        "foreground signal and daemon cancellation cleanup"} <= set(checks["hosts"]["contracts"])
assert "gateway replacement preserves healthy model and durable stop" in checks["hosts"]["gateway"]
for digest in [*checks["binaries"].values(), *checks["host_binaries"].values()]:
    assert len(bytes.fromhex(digest)) == 32

lease(read("lease.json"))
actual = read("business.json")
assert actual["binary"] == checks["binaries"]["q4t"] != old["binary"]
assert actual["guardian"] == checks["binaries"]["q4t-guardian"]
assert actual["pending_ledger_unchanged"] and 0 < actual["reader_overlap_ms"] < 250
assert actual["excluded"] == ["status", "start", "stop"]
assert business(actual) == [("ready", 200), ("config", 200), ("plain", 200)]
assert actual["plain"] == "42" and actual["passed"]
print("Verified startup with overlapping readers, exclusion and cleanup")
