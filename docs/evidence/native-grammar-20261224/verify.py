"""Validate the bounded grammar and worker observations for #1540."""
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
assert len(set(checks["host"])) == 201
assert len(checks["real_vocabulary"]) == 6
assert set(checks["first_workspace_failure"]) < set(checks["real_vocabulary"])
assert len(checks["first_workspace_failure"]) == 5
assert set(checks["real_vocabulary"]) < set(checks["host"])
assert checks["fixture_setup_failures"] == checks["fixture_recheck"] == 11
assert set(checks["initial_capability_failure"]) < set(checks["same_definitions_recheck"])
assert len(checks["same_definitions_recheck"]) == 18
assert {"custom_grammar_lark_group_imports_and_aliased_terminal_skips",
        "custom_grammar_lark_reference_prefixes_and_repeat_forms",
        "custom_grammar_lark_lexeme_boundaries_and_initial_skip",
        "custom_grammar_lark_worker_distinguishes_invalid_client_syntax",
        "native_grammar_recursive_token_mask_matches_committed_step",
        "native_grammar_utf8_split_boundaries_and_multiple_stops",
        "native_grammar_left_recursion_and_nullable_alternatives",
        "native_grammar_bad_definitions_and_depth_are_bounded",
        "structured_decoder_required_named_and_parallel_masks",
        "custom_grammar_worker_enforces_actual_encoded_token_mask",
        "schema_string_syntax_large_length_compact_exact_boundaries",
        "tool_result_schema_worker_cancel_deadline_and_independent_slot"
        } < set(checks["host"])
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert checks["native_symbols"] > 0 and not checks["external_grammar_symbols"]
assert not checks["python_or_rust_shim_called"]
for key in ("clean", "build"):
    assert not checks[key]["external_grammar"] and checks[key]["commands"] > 0

diff = read("comparison.json")
assert diff["previous"] == checks["base"] == "fc29295bb998b390a9134cf24a22c89c6e85531b"
assert diff["conversion_sha256"] == diff["basic"]["old_sha256"]
assert diff["padding_bits"] == [282, 283]
for key, plans, decisions, masks, tokens, delta in [
    ("basic", 30, 245, 9290, 282, 0),
    ("expanded", 60, 2986, 85879, 282, 0),
    ("model", 17, 31, 311, 248077, 1),
]:
    row = diff[key]
    assert (row["plans"], row["decisions"], row["masks"]) == (plans, decisions, masks)
    assert row["tokens"] == tokens and row["different_ids"] == row["wrong_masks"] == delta
    assert row["unequal_steps"] == row["status_diff"] == 0
    for field in ("old_sha256", "candidate_sha256"):
        assert len(bytes.fromhex(row[field])) == 32
assert diff["model"]["examples"] == {"16": [2, 1, 2072, False]}
case = diff["recursive_case"]
assert case["tokens"] == [7, 2072] and case["decoded"] == ["(", "())"]
assert case["native_allowed"] and not case["previous_allowed"]
assert case["old_terminal"] and case["new_terminal"]
# The production selected by the fixture wraps its own language in
# parentheses or emits the empty string.
def nested(text):
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    return not text


word = "".join(case["decoded"])
assert case["ebnf"] == 'root ::= "(" root ")" | ""'
assert word == case["texts"][2] and nested(word)
assert not any(map(nested, ("())", word + "x", word + ")", "()()")))

dialect = read("dialect.json")
assert dialect["plans"] == 143 and dialect["valid"] == 110 and dialect["texts"] == 36
assert dialect["previous_mismatches"] == 71 and dialect["current_mismatches"] == 0
hashes = dialect["hashes"]
assert hashes["previous"] == hashes["compare-g4"] != hashes["compare-g2"]
for digest in hashes.values():
    assert len(bytes.fromhex(digest)) == 32

first = read("first.json")
lease(first["lease"])
result = first["business"]
assert business(result) == [
    ("ready", 200), ("config", 200), ("caps", 200), ("regex", 200),
    ("lark", 200), ("schema", 200), ("counted", 200), ("invalid", 400),
    ("tool_invalid", 400), ("tool_bound", 503), ("from_tool", 200),
    ("named", 200), ("plain", 200)]
assert result["backend"] == {"backend": "q4t_native",
                             "backend_revision": "q4t-grammar-v1", "available": True}
assert result["regex"] == result["lark"] == "READ docs/MODEL.md 1 16"
assert result["stream_done"] and result["from_tool"] == {"model_id": "qwen4_exp"}
assert result["named"] == {"path": "docs/MODEL.md", "count": 16}
assert result["answer"] == result["counted"] == {"value": "中国", "amount": 1.25}
assert [r["error"]["code"] for r in result["requests"] if r["code"] >= 400] == [
    "constraint_compile_failed", "constraint_compile_failed", "constraint_resource_exhausted"]
assert result["passed"] and result["plain"] == "42"
busy = read("startup.json")
lease(busy["lease"], failed=True)
assert busy["binary"] == checks["binaries"]["q4t"]
assert busy["issue"] == 1542 and busy["exit_code"] == 1 and busy["port_closed"]
assert busy["requests"] == [] and "busy or transitioning" in busy["message"]
assert busy["idle"]["state"] == busy["idle"]["desired"] == "STOPPED"
assert busy["idle"]["generations"] == {"controller": 0, "model": 0}
assert busy["idle"]["revision"] == 0 and busy["idle"]["cleanup_confirmed"]

failed = read("failed.json")
lease(failed["lease"], failed=True)
before = failed["business"]
lease(read("lease.json"))
after = read("business.json")
prefix = [("ready", 200), ("config", 200), ("caps", 200), ("lark", 200)]
assert business(before) == prefix + [("invalid_import", 502)]
assert business(after) == prefix + [("invalid_import", 400), ("plain", 200)]
assert not before.get("passed") and after["passed"] and after["plain"] == "42"
assert after["binary"] == checks["binaries"]["q4t"]
assert after["guardian"] == checks["binaries"]["q4t-guardian"]
assert len({r["binary"] for r in (before, after, result)}) == 3
for r in before, after:
    assert r["stream_done"] and r["lark"] == result["lark"]
    assert r["backend"] == result["backend"]
assert [r["request_sha256"] for r in before["requests"][3:]] == [
    r["request_sha256"] for r in after["requests"][3:5]]
assert before["requests"][4]["error"]["code"] == "constraint_worker_failed"
assert after["invalid_import"] == "constraint_compile_failed"
assert after["requests"][4]["error"]["code"] == after["invalid_import"]
assert after["requests"][4]["error"]["message"] == "invalid Lark grammar in output constraint"
print("Verified native structured output, token masks, worker and Thor observations")
