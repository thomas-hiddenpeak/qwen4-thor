"""Recheck the sanitized C++ regex and worker observations for #1531."""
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


def business(row, failed=False, counted=False):
    assert row["observed"]["structured_backend"] is True
    assert row["regex"] == row["lark"] == "READ docs/MODEL.md 1 16"
    assert row["stream_done"] and row["answer"] == {"value": "中国", "amount": 1.25}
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
    cases = [(r["name"], r["code"]) for r in row["requests"]]
    assert cases[:5] == [(n, 200) for n in ("ready", "config", "regex", "lark", "schema")]
    if failed:
        assert cases[5:] == [("invalid", 502)] and not row.get("passed")
        assert row["requests"][5]["error"]["code"] == "constraint_worker_failed"
        return
    if counted:
        assert cases.pop(5) == ("counted", 200)
        assert row["counted"] == row["answer"]
    assert cases[5:] == [("invalid", 400), ("tool_invalid", 400),
                         ("tool_bound", 503), ("plain", 200)]
    for item in row["requests"][-4:-2]:
        assert item["error"]["code"] == "constraint_compile_failed"
        assert item["error"]["message"] == "invalid regular expression in output constraint"
    assert row["requests"][-2]["error"]["code"] == "constraint_resource_exhausted"
    assert row["passed"] and row["plain"] == "42"


checks = read("checks.json")
assert len(set(checks["host"])) == 149
assert checks["summary"] == "149 tests, 149 passed, 0 failed, 0 skipped"
assert {"custom_grammar_worker_rejects_client_regex_only_at_compile",
        "schema_worker_invalid_regex_is_not_internal_or_empty_schema",
        "schema_language_native_regex_depth_work_and_byte_limits"} <= set(checks["host"])
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["errors"] == [] and checks["inventory"]["inventory_current"]
assert not checks["python_or_rust_shim_called"] and not checks["legacy_regex_symbols"]
assert not checks["build_tool_matches"] and checks["commands"] > 0
assert sorted(checks["regex_objects"]) == [
    f"{name}.cpp.o" for name in ("decimal", "grammar", "graph", "parser", "unicode")]
diff = read("comparison.json")
assert diff["reference"] == checks["base"] and diff["mismatches"] == 0
assert diff["unicode_queries"] == [2458, 2239, 3034, 3034, 0, 0]
assert diff["unicode_sha256"] == "5b5e0fa5dcc2d7a10f50886af881731446da212e504a5beb3f621c97534fb881"
assert hashlib.sha256(Path("src/server/regex_syntax/unicode.inc").read_bytes()).hexdigest() == diff["unicode_sha256"]
for k, n in (("custom", 12153), ("schema", 879), ("match", 25946)):
    assert diff["corpus"][k] == n == sum(diff["corpus"][k + str(i)] for i in range(3))
assert diff["additional"] == {"custom": 102116, "custom0": 34344, "custom1": 67772}
first = read("first.json")
lease(first["lease"], True)
business(first["observation"], True)
lease(read("lease.json"))
final = read("business.json")
business(final, counted=True)
for before, after in zip(first["observation"]["requests"][2:], final["requests"][2:5] + final["requests"][6:7], strict=True):
    assert before["request_sha256"] == after["request_sha256"]
assert final["binary"] == checks["binaries"]["q4t"] != first["observation"]["binary"]
assert final["guardian"] == checks["binaries"]["q4t-guardian"]
assert checks["standalone"] == checks["regex_objects"]
assert {"schema_language_native_regex_counted_suffix_and_scalar_cuts",
        "schema_language_negation_never_restores_excluded_scalars",
        "schema_string_search_terminates_only_actual_line_comments"} <= set(checks["host"])
review = diff["review"]
assert review["counts"] == {"match": 22830, "match0": 22830,
                             "custom": 3926, "custom0": 3926,
                             "schema": 3926, "schema0": 3926}
assert review["delta"] == {"matchresult": 46, "customresult": 23, "schemaresult": 23}
assert review["set_languages"] == 726 and review["set_tests"] == 2904
assert review["set_failures"] == 0 and len(set(review["affected"])) == 23
assert all(pattern.startswith("[^") for pattern in review["affected"])
intermediate = read("intermediate.json")
lease(intermediate["lease"])
business(intermediate["observation"])
assert intermediate["observation"]["binary"] != final["binary"]
print("PASS native regex, worker classification, focused HTTP and cleanup")
