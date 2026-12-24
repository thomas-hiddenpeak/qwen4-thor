"""Validate the bounded markup and worker observations for #1538."""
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
assert len(set(checks["host"])) == 92
assert checks["summary"] == "92 tests, 92 passed, 0 failed, 0 skipped"
assert {"file_package_xml_preserves_expanded_names_unicode_and_whitespace",
        "file_package_xml_rejects_dtd_and_external_internal_entities",
        "file_package_xml_namespace_rebinding_end_events_and_cdata",
        "file_package_xml_strict_controls_and_decoded_byte_budget",
        "file_package_xml_stops_on_callback_error_and_cancellation",
        "file_document_worker_stall_and_crash_have_bounded_owned_recovery",
        "file_office_nested_content_and_independent_capacity_budgets",
        "web_page_actual_sandbox_denies_host_io_process_and_executable_memory",
        "web_page_native_charsets_and_hidden_metadata",
        "file_package_xml_legacy_and_wide_encoding_declarations",
        "web_page_meta_legacy_encodings_inside_sandbox",
        "web_page_multiple_implied_ends_reset_hidden_state",
        "web_page_html_recovers_implicit_ends_and_filters_links",
        "web_page_actual_http_body_drives_provenance_and_parser"
        } <= set(checks["host"])
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert not checks["build_tool_matches"] and not checks["python_or_rust_shim_called"]
assert not checks["xml_headers"]
assert {"libarchive", "libxml2.so", "xmlReaderForMemory", "htmlReadMemory",
        "xmlTextReaderRead"} <= set(checks["absent"])
final = read("final-host.json")
assert final["binaries"]["q4t"] != checks["binaries"]["q4t"]
assert {k: v for k, v in final.items() if k != "binaries"} == {
    k: v for k, v in checks.items() if k != "binaries"}
diff = read("comparison.json")
assert diff["reference"] == checks["base"] == "d9d2ba8938c6eb5667119d6a06fa6cba58ec44d2"
assert diff["xml"]["counts"] == {
    "office": 93, "namespace": 1300, "encoding": 744, "charset": 4, "reject": 2100}
assert diff["html"]["counts"] == {
    "named": 253, "mixed": 1800, "implicit": 410, "charset": 64, "no_charset": 7}
for key in ("xml", "html"):
    assert not diff[key]["system_parser"]
    assert len(bytes.fromhex(diff[key]["sha256"])) == 32
lease(read("lease.json"))
result = read("business.json")
assert result["binary"] == checks["binaries"]["q4t"]
assert result["guardian"] == checks["binaries"]["q4t-guardian"]
assert business(result) == [
    ("ready", 200), ("config", 200), ("upload", 200), ("verified", 200),
    ("invalid", 400), ("preserved", 200), ("answer", 200),
    ("delete", 200), ("absent", 404), ("plain", 200)]
assert result["requests"][4]["error"]["code"] == result["rejection"] == "invalid_file_document"
assert result["requests"][8]["error"]["code"] == "object_not_found"
for i in (3, 5):
    assert result["requests"][i]["body_sha256"] == result["source"]
assert result["from_id"] and result["deleted"] and result["completed"]
assert result["answer"] == {"value": 7319}
assert result["passed"] and result["plain"] == "42"
first = read("initial.json")
lease(first["lease"])
assert business(first["business"]) == business(result)
assert first["business"]["answer"] == result["answer"]
assert first["business"]["source"] != result["source"]
assert first["business"]["binary"] != result["binary"]
review = read("review.json")
for version in ("initial", "revised"):
    groups = review[version]
    assert {k: v["cases"] for k, v in groups.items()} == {
        "bare": 24, "style": 24, "script": 24, "comment": 24,
        "xml_label": 12, "hidden": 4}
    assert sum(v["mismatches"] for v in groups.values()) == (
        98 if version == "initial" else 0)
    assert all(len(bytes.fromhex(v["sha256"])) == 32 for v in groups.values())
assert len({v["sha256"] for v in review["wide"]}) == 20
for sample in review["wide"]:
    name = sample["encoding"]
    valid = sample["declared"] in {name, name[:-2]}
    assert sample["status"][1:] == [200, 200 if valid else 400]
print("Verified native XML and HTML processing, worker and Thor observations")
