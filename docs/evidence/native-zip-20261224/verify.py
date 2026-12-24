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
for prefix in ("", "missing_"):
    assert len(set(checks[prefix+"host"])) == 61
    assert checks[prefix+"summary"] == "61 tests, 61 passed, 0 failed, 0 skipped"
    assert {"file_package_native_zip_exact_budget_and_cancellation",
            "file_package_deflate_checks_eof_distance_and_output_ownership",
            "file_package_native_compression_methods_check_exact_end_and_cancel",
            "file_package_zstd_restarts_each_frame_and_bounds_total_bytes",
            "file_package_empty_zip64_descriptor_is_never_read_as_zip32",
            "file_package_unicode_path_uses_local_identity_before_deduplication",
            "file_document_worker_stall_and_crash_have_bounded_owned_recovery",
            "file_office_nested_content_and_independent_capacity_budgets",
            "skill_directory_zip_roundtrip_validates_folded_yaml_and_exact_file_bytes"
            } <= set(checks[prefix+"host"])
assert "file_package_legacy_method_uses_separate_bounded_worker" in checks["host"]
assert "file_package_legacy_missing_returns_503_native_still_works" in checks["missing_host"]
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert not checks["build_tool_matches"] and not checks["python_or_rust_shim_called"]
assert not checks["archive_headers"] and checks["legacy_decoder_soname_present"]
assert "archive_write_new" in checks["absent"]

diff = read("comparison.json")
assert diff["reference"] == checks["base"]
for mode in ("full", "native"):
    table = diff[mode]["cases"]
    assert table["file_package"] == 9 and table["file_office"] == 17
    assert table["deflate"] == 616 and table["stored"] == 56
    assert table["bzip2"] == table["lzma"] == 112
    assert table["writer"] == 130 and not table.get("writer_differences")
    assert table["empty_lzma_restored"] == 8
    assert len(bytes.fromhex(diff[mode]["sha256"])) == 32
assert diff["native"]["cases"]["needs_legacy_ppmd"] == 1
assert diff["full"]["cases"]["other"] == 8
for method, cases in (("deflate", 6300), ("bzip2", 410), ("lzma", 410), ("zstd", 740)):
    assert diff[method]["pairs"] == cases and diff[method]["checks"] == cases * 5
    assert len(bytes.fromhex(diff[method]["digest"])) == 32
assert not diff["zstd"]["mismatches"]
assert diff["xz"]["single"] == 96 and diff["xz"]["multi"] == 12
edge = diff["edge"]["results"]
for name in ("offset0", "offset1", "zip64_index", "eocd_comment"):
    assert edge[name] == [1, 1, 1]
for name in ("zip64_split", "empty_lzma_broken", "empty_lzma_truncated"):
    assert edge[name] == [-400, -400, -400]
assert edge["empty_lzma_valid"] == [-400, 1, 1]
for key in ("xz_filter_3", "xz_filter_4", "xz_filter_5", "xz_filter_7",
            "xz_filter_8", "sample_ppm"):
    assert edge[key] == [1, 1, -503]
assert edge["office_ppm"] == [2, 2, -503]

review = diff["review"]
frames = review["frames"]
assert sum(r["cases"] for r in frames.values()) == 214
assert sum(r["old_differences"] for r in frames.values()) == 112
for kind, count in (("concat", 49), ("skip", 16)):
    assert frames[kind]["initial_differences"] == frames[kind]["cases"] == count
    assert frames[kind]["old_differences"] == 0
for kind in ("inconsistent", "short"):
    assert frames[kind]["old_differences"] == frames[kind]["cases"] == 56
names = review["names"]["cases"]
assert set(names) == {"neither", "local", "both", "central", "duplicate", "conflict"}
for kind, row in names.items():
    assert row["cases"] == 12 and row["prior"] == (12 if kind == "conflict" else 0)
    assert row["initial"] == (12 if kind in ("local", "central") else 0)
initial = read("initial.json")
lease(initial["lease"])
assert business(initial["business"])[-1] == ("plain", 200)
assert initial["business"]["passed"] and initial["business"]["plain"] == "42"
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
assert result["methods"] == [8, 0, 12, 14, 93, 95, 0, 93, 8]
assert sorted(set(result["methods"])) == diff["methods"]
assert result["verified"]["mixed"] != initial["business"]["verified"]["mixed"]
assert result["versions"] == ["1", "2", "3"]
assert result["passed"] and result["plain"] == "42"
print("Validated native ZIP, isolated compatibility reads, HTTP and cleanup")
