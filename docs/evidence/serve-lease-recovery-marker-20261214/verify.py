"""Verify private-lease admission on this source and retain the Thor host observations."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reproduce import ROOT, exercise


def read(name):
    return json.loads((HERE / name).read_bytes())


def tests(log, count, *, failed=False):
    text = (HERE / (log + ".log")).read_text()
    names = re.findall(r"^test_\w+ \(([^)]+)\) \.\.\. ", text, re.M)
    assert len(names) == len(set(names)) == count
    assert f"Ran {count} tests in " in text
    if failed:
        assert "FAILED (errors=2)" in text
        assert "tree custody requires its original single-threaded owner" in text
    else:
        assert "\nOK\n" in text and "... skipped " not in text and "Warning:" not in text
    return set(names)


def main():
    thor = read("thor.json")
    assert thor["arch"] == "aarch64" and "Jetson AGX Thor" in thor["model"]
    assert thor["model_starts"] == thor["gpu_domain_changes"] == 0
    registered = read("../serve-inference-contract-release-20261214/issued.json")["publication"]
    assert registered["publication_revision"] == 782 and set(thor["registered"]) == {"primary", "fallback"}
    for role, package in thor["registered"].items():
        assert package["manifest"] == registered[role]
        for name in ("service.py", "controller.py", "child.py", "outer_runtime.py"):
            assert package["sources"][name] == thor["before"][name]
        # The independent disarm repair postdates these two packages.
        assert package["sources"]["device_domain.py"] != thor["before"]["device_domain.py"]
    inventory = json.loads((ROOT / "tools/serve_audit/inventory.json").read_bytes())
    for name, digest in thor["before"].items():
        path = "tools/serve_recovery/" + name
        assert digest != sha256((ROOT / path).read_bytes()).hexdigest() == inventory["sources_sha256"][path]
    expected = {kind + "-" + owner: "admission" if kind == "absent" else "gpu_recovery_required"
                for kind in ("absent", "file", "dangling", "directory")
                for owner in ("owned", "borrowed")}
    assert read("before.json") == dict.fromkeys(expected, "admission")
    assert exercise() == read("after.json") == expected
    guardian = tests("native-guardian", 2)
    assert tests("standalone-build", 2) == guardian
    assert "[100%] Built target q4t_guardian" in (HERE / "standalone-build.log").read_text()
    mixed = tests("mixed-process", 54, failed=True)
    assert "q4t-meminfo" in (HERE / "thread-owner.log").read_text()
    assert mixed == tests("controller", 32) | tests("driver", 20) | guardian
    assert set(re.findall(r"^ERROR: test_\w+ \(([^)]+)\)", (HERE / "mixed-process.log").read_text(), re.M)) == guardian
    passed = mixed | tests("production", 33) | tests("host-tests", 33)
    assert len(passed) == 120
    for key in ("marker_after_child_handshake", "recovery_wait_preserves_stop", "recovery_wait_then_one",
                "recovery_marker_blocks_arm", "recovery_marker_is_reported", "true_device_failure_is_quarantined",
                "restore_signalled_during_preflight", "resume_stopped_never_acquires_gpu"):
        assert any(".test_" + key in name for name in passed), key
    print("8 lease admissions and 120 host test identities verified. No GPU domain or model activation.")


if __name__ == "__main__":
    main()
