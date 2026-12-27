"""Offline consistency checks for two private candidate sets and a blocked run."""

from pathlib import Path
import hashlib
import json
import sys

if not __debug__:
    raise SystemExit("Assertions required")
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from delta import implementation_change


def read(name):
    return json.loads((here / name).read_bytes())


def pin(obj):
    wire = json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(wire.encode()).hexdigest()


def check_lease(attempt):
    data = attempt["lease"]
    assert data["status"] == "COMMAND_FAILED" and data["child_returncode"] == 1
    assert data["compute_backend"] == "nvml" and data["released"]
    assert data["lease_inherited_by_child"] and not data["performance_acceptance"]
    agent = data["nvml"]
    assert agent["status"] == "OK" and agent["worker_reaped"]
    assert agent["queries"] == agent["completed_queries"] > 0


def cleanup(row):
    assert row["model_exit"] == 0 and row["starts"] == 1 and row["ports_free"]
    assert row["registered_unchanged"] and row["profile"] == "light"
    quota = row["quota"]
    assert quota["enabled"] and not quota["poisoned"] and quota["peak_bytes"] > 0
    for k in (
        "live_bytes",
        "charged_bytes",
        "pending_bytes",
        "unknown_bytes",
        "entries",
        "byte_rejections",
        "entry_rejections",
        "stream_rejections",
        "contract_failures",
        "backend_failures",
    ):
        assert quota[k] == 0


host = read("host.json")
source = read("source.json")
biz = read("business.json")
assert host["registered"] == dict(
    revision=796, intent="STOPPED", files=42, locks=5, unchanged=True
)
assert host["inventory_checks"] == 42
tool = host["control"]
checks = host["verification"]
pair = checks["report"]
assert tool["sources"] == 125 and len(tool["rejected"]) == 26
assert (
    tool["packager"] == checks["tool"]
    and checks["reverse_checked"]
    and checks["inputs_unchanged"]
)
assert pair["format"] == "q4t-managed-image-pair-v1"
assert not pair["deployment_authorized"] and not pair["model_actions"]
assert pair["primary"]["engine_sha256"] != pair["fallback"]["engine_sha256"]
rejected = set(checks["rejected"])
assert len(rejected) == len(checks["rejected"]) == 47
assert {
    "alias",
    "swapped pins",
    "same engine in a copy",
    "different Live set",
    "self-issued control",
    "hard-linked manifest",
    "noncanonical manifest with new pin",
} <= rejected
plan = source["plan"]
assert plan["mode"] == "independent" and len(plan["retained_fallback_inputs"]) == 3
assert plan["source_count"] == plan["fallback_source_count"] == 1215
roles = ("primary", "fallback")
expected = {("previous/" + s, "candidate/" + d) for s in roles for d in roles}
expected |= {
    ("candidate/" + s, "candidate/" + d) for s in roles for d in roles if s != d
}
assert len(plan["transitions"]) == plan["needs_review"] == 6
assert {
    (e["source"], e["target"])
    for e in plan["transitions"]
    if e["status"] == "needs_review"
} == expected
assert biz["stage"] == "INCOMPLETE" and not biz["deployment_authorized"]
for name in ("initial", "combined"):
    check_lease(biz[name])
cleanup(biz["initial"]["observed"])
assert biz["initial"]["observed"]["status"] == "INCOMPLETE"
combined = biz["combined"]
assert combined["protected_files"] == 20
assert (
    combined["delta_sha256"]
    == hashlib.sha256((here / "delta.py").read_bytes()).hexdigest()
)
old = {
    "uploads": {"md5": "optional_system_libcrypto_request_local"},
    "structured_output": {
        "backend": "xgrammar",
        "backend_revision": "ca1acf28bf35b9ba9092800b69aebc7d4ce1f7a7",
        "available": True,
    },
}
new = implementation_change(old)
assert new["structured_output"] == dict(
    backend="q4t_native", backend_revision="q4t-grammar-v1", available=True
)
assert new["uploads"]["md5"] == "optional_native_request_local"
assert implementation_change(new, reverse=True) == old
for role, other, version in [
    ("primary", "fallback", "2.8.1"),
    ("fallback", "primary", "2.33.0"),
]:
    tree = source["roles"][role]
    assert (
        tree["base"] == "c0e67f2dca592ad802d5e3a72c0172e8f3b9db6f"
        and tree["files"] == 6273
    )
    assert tree["source"] != source["roles"][other]["source"]
    assert tree["options"] == dict(
        LEGACY_SERVICE="OFF", LEGACY_SHELL="OFF", NATIVE_TLS="ON", XGRAMMAR="ON"
    )
    image = host["images"][role]
    assert pin(image) == pair[role]["images_sha256"]
    control = image["control"]
    assert (
        pin(control)
        == image["control_manifest_sha256"]
        == pair["control_manifest_sha256"]
        == tool["digest"]
    )
    live = image["live_workers"]
    assert pin(live) == image["engine_images_sha256"]
    assert live["engine_sha256"] == pair[role]["engine_sha256"]
    assert live["files"] == pair["live_worker_files"]
    programs = [
        *control["files"],
        "engine/q4t",
        *("engine/" + k for k in live["files"]),
    ]
    assert len(control["files"]) == 7 and len(programs) == 11
    direct = read("direct.json")
    assert set(programs) == direct.keys()
    assert all(
        deps
        and not any(
            word in name.lower()
            for name in deps
            for word in ("libpython", "libnode", "libjs", "libquickjs", "libv8")
        )
        for deps in direct.values()
    )
    assert "libssl.so.3" in direct["engine/q4t-live-sip"]
    assert "libgstreamer-1.0.so.0" in direct["engine/q4t-live-webrtc"]
    for prefix in ("changed ", "mode ", "hard link "):
        assert all(prefix + k in rejected for k in programs)
    handoff = host["eval"][role]
    assert handoff["readers"] == [role, other, role]
    assert [x["status"] for x in handoff["rows"]] == [201, 200, 200]
    for result in handoff["rows"]:
        assert (
            result["other"] == 409
            and result["count"] == 1
            and not result["half_passed"]
        )
        assert result["effective"] == [0, 1] and result["default_stored"] == (
            role == "primary"
        )
    row = combined["light"][role]
    cleanup(row)
    assert row["role"] == role and row["status"] == "PASS"
    assert row["engine"] == pair[role]["engine_sha256"]
    assert row["ingress"] == control["files"]["bin/q4t-ingress"]
    assert row["protocol"] == plan["bindings"]["candidate"][role]["protocol_sha256"]
    assert row["sdk"] == dict(
        official_python=version,
        stored_matches=True,
        foreign_status=404,
        requests=4,
        model_requests=2,
    )
    assert row["http_calls"] == 5 and row["model_requests"] == 2
    a = row["before_allocations"]
    assert (
        a["state"] == "admitted"
        and a["observed_available_bytes"] >= a["required_bytes"] == 114234016052
    )
    samples = [
        s for s in combined["samples"] if s["cap"] == "light" and s["role"] == role
    ]
    assert len(samples) >= 4 and all(
        s["available"] >= s["threshold"] == a["required_bytes"] + (512 << 20)
        for s in samples[-4:]
    )
gate = combined["primary"]
assert gate["starts"] == 0 and gate["required_bytes"] == 120783008684
assert gate["driver_reserve_bytes"] == 512 << 20
samples = [s for s in combined["samples"] if s["cap"] == "primary"]
assert len(samples) == gate["wait_seconds"] == 120
assert all(s["available"] < s["threshold"] == 121319879596 for s in samples)
assert max(s["available"] for s in samples) == 120450924544
print("PASS host pair checks. Integrated qualification remains blocked.")
