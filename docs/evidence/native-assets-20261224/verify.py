"""Verify the native model inventory observations recorded for #1546."""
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
assert checks["base"] == "47d83c1eab08d58abd7f9e32cc9a4ddef6385fb6"
assert not checks["interpreter_shim_called"]
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
for stage, expected in (("contracts", 33), ("gateway", 21)):
    assert len(checks["hosts"][stage]) == expected
    assert checks["first_attempt"][stage]["last"][-1] == "CLI timeout"
assert {"model inventory, links, bounds, legacy and live stop",
        "missing PLE and prelaunch shard replacement",
        "interrupted, stale, recovery and inventory permits",
        "native version switch, pins, stale replay and rollback"} <= set(
            checks["hosts"]["contracts"])
second = checks["second_attempt"]
assert second["contracts_last"] == "replaced shard was not caught before a grant"
assert second["observed"] == {
    "state": "QUARANTINED", "model_generation": 0,
    "reason": "identity_invalid", "quarantine": "identity_invalid"}
assert second["gateway"] == 21
assert checks["comparison"] == [
    {"name": "registered", "metadata": 11, "assets": 223, "matched": True},
    {"name": "synthetic", "metadata": 6, "assets": 11, "matched": True}]
assert checks["private_checks"] == [
    "PASS old engine init, native check, upgrade, byte-exact rollback and old reader",
    "PASS old reader rejects new envelope",
    "PASS each required class missing without state publication",
    "PASS nonregular and linked inventory rejected before state publication",
    "PASS detected replace during metadata read before state publication",
    "PASS detected mutate during metadata read before state publication",
    "PASS previous ingress refused before new state creation",
    "PASS matching ingress accepted, no model launched"]
fix = checks["path_fix"]
assert fix["initial_head"] == "6bd3755de672ea19384a2c911c8487b2cf5786a1"
assert set(fix["strict"]) == set(checks["strict"])
assert fix["comparison"] == checks["comparison"]
assert fix["private_checks"] == checks["private_checks"]
assert fix["inventory"]["inventory_current"] and not fix["inventory"]["errors"]
assert fix["binaries"]["q4t"] != checks["binaries"]["q4t"]
assert len(fix["hosts"]["objects"]) == 8 and len(fix["hosts"]["models"]) == 10
assert "separate model, state, lease and object paths" in fix["hosts"]["objects"]
assert fix["counterexample"] == [
    "reproduced initial acceptance then refusal after local object appeared",
    "fixed refusal without publication or object I/O"]
lease(read("lease.json"))
run = read("business.json")
assert business(run) == [("ready", 200), ("config", 200), ("plain", 200)]
assert run["passed"] and run["registered_match"] and run["live_recheck"]
assert run["inventory"] == {"format": "q4t-model-inventory-v1",
                            "model_assets": 223, "model_files": 11}
assert run["plain"] == "42"
assert run["binary"] == checks["binaries"]["q4t"]
assert run["guardian"] == checks["binaries"]["q4t-guardian"]
assert checks["registered"] == ["service STOPPED STOPPED 796 stable False", "unchanged"]
print("PASS native model inventory, original state, gateway and Thor cleanup")
