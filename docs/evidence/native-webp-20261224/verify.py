"""Verify the recorded still-image decoder and its scoped device results."""
import hashlib
import json
from pathlib import Path

if not __debug__:
    raise SystemExit("Enable assertions")
evidence = Path(__file__).resolve().parent


def read(name):
    return json.loads((evidence / name).read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


checks = read("checks.json")
business = read("business.json")
cases = read("comparisons.json")
lease = read("lease.json")
manifest = read("change-validation.json")
assert len(set(checks["inputs"])) == 7
assert digest(":".join(manifest["inputs"][n] for n in checks["inputs"]).encode()) == checks["source_sha256"]
assert len(checks["direct_links"]) == 3
assert not checks["former_webp_build_flags"] and not checks["former_webp_decoder_symbols"]
assert len(checks["host"]) == 8 and all(s.startswith("[PASS]") for s in checks["host"][:-1])
assert checks["host"][-1] == "7 tests, 7 passed, 0 failed, 0 skipped"
assert checks["registered_revision"] == 796 and checks["registered_state"] == "STOPPED"
assert not checks["automatic_start"] and not checks["registration_changed"]
assert cases["generated"] == 720 and cases["originals"] == 5
assert cases["yuv"] == cases["unfiltered"] == "accepted 363 bad 0 invalid 0"
assert "diff 132 bytes 370507" in cases["original"][3]
assert "diff 2 bytes 5" in cases["after_filter"][3] and len(cases["remaining"]) == 2
expected = [f"END {name} total {count} diff 0 bytes 0 rejected 0" for name, count in [
    ("lossless preview", 246), ("lossless rgb", 362), ("lossless rgba", 362),
    ("lossy preview", 254), ("lossy rgb", 363), ("lossy rgba", 363)]]
assert cases["corrected"] == expected == cases["clang_sanitizer"][:-1]
assert cases["clang_sanitizer"][-1] == "mutations 4320 refused 2268 shape-checked 2052"
assert lease["released"] and lease["lease_inherited_by_child"] and not lease["performance_acceptance"]
assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
nvml = lease["nvml_session"]
assert nvml["worker_reaped"] and nvml["status"] == "OK"
assert nvml["queries"] == nvml["completed_queries"] > 0
assert business["binary"] == checks["programs"]["q4t"]
assert [(c["name"], c["http"]) for c in business["calls"]] == [
    ("capabilities", 200), ("webp", 200), ("stored", 200),
    ("alpha", 200), ("invalid", 400), ("chat", 200)]
for label in ["alpha", "webp"]:
    assert business[label]["answer"] == {"appearance": "multicolor"}
    assert business[label]["finish"] == "stop"
assert business["webp"]["done"] and business["webp"]["matches_stored"]
assert business["invalid"] == "invalid_file_image" and business["chat"]["text"].strip() == "42"
assert business["ready_after"] and business["returncode"] == 0
assert business["closed"] and business["drained"] and not any(business["release"].values())
assert business["libwebp"] and not any(business["libwebp"].values())
print("PASS native WebP comparisons, host contracts, HTTP and cleanup")
