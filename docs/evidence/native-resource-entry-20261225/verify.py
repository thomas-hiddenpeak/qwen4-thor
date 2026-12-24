"""Verify the linked CPU and bounded device receipts for native resource entry."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Enable assertions")
base = Path(__file__).resolve().parent


def read(name):
    return json.loads((base/name).read_bytes())


def validate(lease, r, success):
    assert lease["released"] and lease["lease_inherited_by_child"]
    assert lease["compute_backend"] == "nvml" and not lease["performance_acceptance"]
    assert lease["status"] == ("COMPLETED" if success else "COMMAND_FAILED")
    assert lease["child_returncode"] == (0 if success else 1)
    monitor = lease["nvml_session"]
    assert monitor["status"] == "OK" and monitor["worker_reaped"]
    assert monitor["completed_queries"] == monitor["queries"] > 0
    assert r.get("passed", False) == success
    assert r["generation"] == 1 and r["unbound_denied"] and r["revocation_rejects_entry"]
    assert r["exit"] == 0 and r["roles_exited"] and r["port_closed"] and r["empty_removed"]
    assert r["stop"] == dict(state="STOPPED", desired="STOPPED", cleanup_confirmed=True,
                             stop_durable=True, generations=dict(controller=1, model=1))
    assert [row["phase"] for row in r["inspections"]] == ["before", "after"]
    for row in r["inspections"]:
        assert row["roles"] == ["controller", "guardian", "journal", "model"]
        assert all(row[key] is True for key in ("uid_gid_saved", "groups", "member",
                   "no_new_privs", "no_caps", "same_generation", "no_admin_fd", "no_python"))
    assert [c["label"] for c in r["requests"]] == ["initial", "withdrawn"]
    for c in r["requests"]:
        assert c["status"] == 200 and c["text"] == "42" and c["finish"] == "stop"
        assert re.fullmatch("[0-9a-f]{64}", c["sha256"]) and c["tokens"] > 0
    assert r["policy"]["service"] == dict(memory_high_bytes=106496 << 20,
                                           memory_max_bytes=120832 << 20, pids_max=1024)
    assert not r["policy"]["physical_ram_limit"]
    assert set(r["programs"]) == {"q4t", "q4t-guardian", "q4t-ingress",
                                  "q4t-resource-enter", "q4t-resource-control"}
    assert all(re.fullmatch("[0-9a-f]{64}", h) for h in r["programs"].values())


checks = read("checks.json")
prior = read("../native-resource-admin-20261225/device.json")
assert checks["admin"] == prior["admin"] and checks["device"] == prior["device"]
assert len(set(checks["entry"])) == 7
assert checks["owner"] == ["test_distinct_states_with_same_installation",
                           "test_final_admission_loss"]
assert checks["first_late_loss_last_failure"] == 1 and checks["host_service_reran"]
assert set(checks["host"]) == {f"native_{v}_contracts" for v in
                               ("model", "object", "memory", "service", "resource_observer")}
assert checks["contracts"][-1] == "comparisons 9 rejections 91"
assert checks["first_owner_refusal_failed"] and checks["first_stop_assertion_failed"]
assert checks["registered_revision"] == 796 and checks["registered_state"] == "STOPPED"
assert not checks["registration_changed"] and not checks["automatic_start"]
assert checks["model_starts"] == 4
assert set(checks["direct_checks"]) == {"entry", "guardian", "engine", "resource", "ingress"}
assert checks["launcher_imports"] == ["fexecve"]
for name in ("q4t-resource-control", "q4t-resource-enter"):
    assert checks["admin_needed"][name] == prior["needed"]
first, retry = read("attempt-1.json"), read("attempt-2.json")
validate(first["lease"], first["http"], False)
validate(retry["lease"], retry["http"], True)
assert first["http"]["programs"] == retry["http"]["programs"]
third = read("attempt-3.json")
validate(third["lease"], third["http"], True)
assert third["http"]["foreign_control_denied"]
business = read("business.json")
validate(read("lease.json"), business, True)
assert business["foreign_control_denied"]
assert retry["http"]["programs"]["q4t"] != business["programs"]["q4t"]
print("PASS native entry, owner-specific lifecycle, HTTP continuity and lease cleanup")
