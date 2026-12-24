"""Validate the bounded ZIP and worker observations for #1535."""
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
assert len(set(checks["host"])) == 65
assert checks["summary"] == "65 tests, 65 passed, 0 failed, 0 skipped"
assert {"file_package_native_zip_exact_budget_and_cancellation",
        "file_package_ppmd_uses_one_bounded_worker",
        "file_package_randomized_bzip2_reverses_bits_before_runs",
        "file_package_ppmd_requires_exact_termination_and_valid_properties",
        "file_package_xz_arm64_page_and_link_then_delta",
        "file_package_xz_x86_overlapping_displacements_then_delta",
        "file_document_worker_stall_and_crash_have_bounded_owned_recovery",
        "file_office_nested_content_and_independent_capacity_budgets",
        "skill_directory_zip_roundtrip_validates_folded_yaml_and_exact_file_bytes"
        } <= set(checks["host"])
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert not checks["build_tool_matches"] and not checks["python_or_rust_shim_called"]
assert not checks["archive_headers"]
assert {"libarchive", "archive_read_new", "archive_write_new",
        "legacy_zip_codec_required", "LoadLegacyZip"} <= set(checks["absent"])
san = checks["sanitizers"]
assert san["first_exit"] == 124 and len(san["shards"]) == 8
assert [sum(items) for items in zip(*san["shards"])] == [268, 2149]
diff = read("comparison.json")
assert diff["reference"] == checks["base"] == "a1ec9283e43dd53052acc6e030bbdcbe548889dd"
assert diff["archive_not_mapped"]
assert diff["native"]["cases"] == {
    "file_package": 9, "file_office": 17, "deflate": 616, "stored": 56,
    "bzip2": 112, "lzma": 112, "writer": 130, "other": 8}
expected = {f"a{i:03d}" for i in range(235)} | {f"c{i}" for i in range(3)}
expected |= {f"b{i:02d}-{kind}" for i in range(10) for kind in range(3)}
assert set(diff["ppm"]["matches"]) == expected and diff["ppm"]["checks"] == 268 * 6
filters = {"arm64", "arm", "armthumb", "sparc", "powerpc", "ia64", "x86", "delta"}
assert diff["filters"]["pairs"] == {"randomized": 16, **dict.fromkeys(filters, 38)}
assert diff["filters"]["checks"] == 1600
for key in ("native", "ppm", "filters"):
    assert len(bytes.fromhex(diff[key]["sha256"])) == 32
assert set(diff["mixed"]) == filters | {"random", "ppmd"}
for name, row in diff["mixed"].items():
    assert row["method"] == {"random": 12, "ppmd": 98}.get(name, 95)
    assert row["output"] > 0 and row["stored"] > 0
    for key in ("plain_sha256", "payload_sha256"):
        assert len(bytes.fromhex(row[key])) == 32
lease(read("lease.json"))
result = read("business.json")
assert result["binary"] == checks["binaries"]["q4t"]
assert result["guardian"] == checks["binaries"]["q4t-guardian"]
assert business(result) == [
    ("ready", 200), ("config", 200), ("created", 200), ("read", 200),
    ("archive", 200), ("invalid", 400), ("preserved", 200), ("unchanged", 200),
    ("prior", 200), ("mixed", 200), ("getmixed", 200), ("ppmd", 200),
    ("getppmd", 200), ("delppmd", 200), ("delete", 200), ("absent", 404),
    ("plain", 200)]
assert result["requests"][5]["error"]["code"] == "invalid_file_document"
assert result["requests"][-2]["error"]["code"] == "object_not_found"
assert result["same_as_previous_writer"] and result["unchanged"]
for name, index in (("prior", 4), ("prior", 7), ("mixed", 10), ("ppmd", 12)):
    assert result["requests"][index]["body_sha256"] == result["verified"][name]
assert result["methods"] == [8, 0, 12, 14, 93, 95, 0, 93, 8, 12] + [95] * 8 + [98]
assert sorted(set(result["methods"])) == diff["methods"]
assert result["verified"]["mixed"] == diff["mixed_sha256"]
assert result["verified"]["ppmd"] == diff["ppmd_sha256"]
assert result["versions"] == ["1", "2", "3"]
assert result["passed"] and result["plain"] == "42"
print("Validated native ZIP codecs, one worker per import, HTTP and cleanup")
