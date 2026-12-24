"""Verify the L2 image observations for #1543 without running a model."""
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
    quota = row["server_destroyed"]
    assert not quota["poisoned"] and quota["entries"] == 0
    for label in ("charged", "live", "pending", "unknown"):
        assert quota[label + "_bytes"] == 0
    return [(r["name"], r["code"]) for r in row["requests"]]


checks = read("checks.json")
assert checks["base"] == "897d0b88a9e2737f0648a1c03903e09554bd4463"
assert checks["previous_decoder"] == (
    "594c2fe35d49488b4382dbfaec8f98366defca819d916ac95becf3e75f4200b3")
assert checks["previous_sha256"] == checks["current_sha256"]
assert checks["original"] == checks["production"]
assert {k: v["images"] for k, v in checks["production"].items()} == {
    "png": 169, "jpg": 253, "gif": 88}
assert not checks["interpreter_shim_called"] and checks["stbi_symbols"] == 0
assert checks["inventory"]["inventory_current"] and not checks["inventory"]["errors"]
assert set(checks["strict"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("engine", "guardian", "ingress")}
assert checks["native_symbols"] == [
    f"raster::Decoder::{name}(" for name in ("Gif", "Png", "Jpeg")]
assert len(set(checks["host"])) == 95
assert {"vision_png_final_padding_and_sample_depth_transparency",
        "vision_raster_pixels_and_per_invocation_heap_limit",
        "vision_raster_rejects_truncated_or_invalid_data_without_pixels",
        "file_package_ppmd_uses_one_bounded_worker"} <= set(checks["host"])
assert len(set(checks["progress"])) == 3 and len(set(checks["geometry"])) == 36
assert checks["memory"] == [
    "PASS ledger distinguishes C/C++ allocation ownership",
    "PASS persistent_host_response cases=22",
    "PASS processor_owner cpp_failures=41 c_failures=15 successes=8"]
assert checks["quotas"] == [
    "PASS 134 processor calls; 30 quota failures; 80 cancellation boundaries; "
    "ownership empty; concurrent budgets independent"] * 2
processor = checks["processor"]
assert processor["passed"] and len(processor["cases"]) == 4
assert all(x["max_abs"] == 0 and x["floats"] for x in processor["cases"])
jpeg = checks["jpeg"]
assert jpeg["passed"] and jpeg["downstream_exact"]
assert jpeg["source_max_uint8"] == jpeg["source_bound_uint8"] == 1
assert jpeg["different_channels"] == 1059
assert len(checks["linked_png"]["errors"]) == 49
assert len(checks["old_png"]["errors"]) == 8
png = checks["review_png"]
assert not png["errors"] and len(png["outputs"]) == 64
for n in (0, 1, 8, 1024):
    for key, rgba in (("mask1-", "ffffff00"), ("mask2-", "55555500"),
                      ("mask4-", "11111100"), ("mask8-", "2a2a2a00"),
                      ("rgb", "01030600"), ("pal", "2a2a2aff"),
                      ("full", "010101ff"), ("adler", "")):
        for c in (3, 4):
            name = f"{key}{n}-{c}"
            assert png["outputs"][name] == rgba[:c * 2]
            if rgba:
                assert png["outputs"][name] == checks["old_png"]["outputs"][name]
lease(read("initial-lease.json"))
run = read("initial-business.json")
assert run["passed"] and run["drained"]
assert run["observed"]["media_enabled"] and run["observed"]["max_sequences"] == 1
assert "active=0 reason=startup plan: media" in run["startup_plan"]
assert [i["checkpoint"] for i in run["startup_memory"]] == [
    "before_metadata", "before_allocations", "before_ready"]
for item in run["startup_memory"]:
    assert item["admission"]["state"] == "admitted"
assert run["binary"] == checks["first_build"]["q4t"]
assert run["guardian"] == checks["first_build"]["q4t-guardian"]
expected = {"document-jpeg": {"Vision": 12, "Text": 24, "Tools": 8},
            "chart": "b", "motion-forward": {"direction": "left_to_right"},
            "static-gif": "blue", "progressive-jpeg": "red"}
assert business(run) == [(k, 200) for k in ("ready", "config", *expected)] + [
    ("broken-crc", 400), ("plain", 200)]
for key, target in expected.items():
    obs = run["vision"][key]
    value = obs["answer"]
    assert obs["match"] and obs["expected"] == target
    assert obs["stream"] == (key in ("chart", "motion-forward"))
    assert (json.loads(value) if isinstance(target, dict) else value.lower()) == target
assert run["rejection"] == "media_decode_invalid" and run["plain"] == "42"
lease(read("lease.json"))
final = read("business.json")
assert final["passed"] and final["drained"] and final["observed"]["media_enabled"]
assert final["binary"] == checks["binaries"]["q4t"]
assert final["guardian"] == checks["binaries"]["q4t-guardian"]
assert business(final) == [("ready", 200), ("config", 200), ("chart", 200),
                           ("broken-adler", 400), ("broken-crc", 400),
                           ("plain", 200)]
assert final["vision"]["chart"]["stream"]
assert final["vision"]["chart"]["answer"].lower() == "b"
assert final["adler"] == final["rejection"] == "media_decode_invalid"
assert final["plain"] == "42"
assert checks["registered"] == ["service STOPPED STOPPED 796 stable False", "unchanged"]
print("PASS native raster, processor, memory, Thor media and cleanup")
