"""Verify the public projection of the private Thor capacity conversion."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
BEFORE = HERE.parent / "native-admission-20261228"
PAIR = HERE.parent / "native-release-pair-20261228"


def read(path):
    return json.loads(path.read_bytes())


def checksum(value):
    return re.fullmatch("[0-9a-f]{64}", value) is not None


def verify():
    host = read(HERE / "host.json")
    test = read(HERE / "comparison.json")
    assert host["arch"] == "aarch64" and "Thor" in host["model"]
    assert host["registered"] == dict(revision=796, desired="STOPPED", files=42, locks=5, unchanged=True)
    assert host["tool"] == test["tool"] and checksum(test["tool"])
    assert set(host["direct"]) == {"ld-linux-aarch64.so.1", "libc.so.6", "libstdc++.so.6",
                                   "libm.so.6", "libgcc_s.so.1"}
    previous = read(PAIR / "host.json")
    control = host["compiled"]
    originals = previous["images"]["primary"]["control"]["files"]
    assert control["programs"].keys() == originals.keys()
    assert host["changed"] == [k for k, v in originals.items() if control["programs"][k] != v]
    assert host["other_probe_refused"] and host["changed"] == ["bin/q4t-cuda-probe"]
    assert control["sources"] == 126 and host["legacy_directions"] == 2
    pair = previous["verification"]["report"]
    canonical = json.dumps(pair, sort_keys=True, separators=(",", ":")) + "\n"
    assert sha256(canonical.encode()).hexdigest() == host["pair_sha256"]
    assert len(control["rejected"]) == 26 and len(host["pair_rejected"]) == 47
    assert len(host["assembly_rejected"]) == 50
    assert len(set(test["rejected"])) == len(test["rejected"]) == 43
    assert {"too-few", "unequal-lengths"} <= set(test["rejected"])
    assert {"existing", "inside-package", "symlink-input", "symlink-output", "shell",
            "drift", "foreign", "too-fast", "threshold", "owner-id",
            "owner", "late-ready", "overshoot", "lease-release"} <= set(test["rejected"])
    assert host["review"]["executions"] == "34f686946d36fbe37712fad3b83ccaad19a416839b3b0272fd257eab6d7a44fd"
    for name in ("baseline", "capacity", "lease"):
        assert host["review"][name] == sha256((BEFORE / (name + ".json")).read_bytes()).hexdigest()
    receipt = test["receipt"]
    assert checksum(receipt["capacity_evidence_sha256"])
    for key in ("model_actions", "business_qualified", "deployment_authorized"):
        assert receipt[key] is False
    roles = test["runs"]
    assert set(roles) == {"primary", "fallback"}
    assert all(set(r) == {"primary", "light"} for r in roles.values())
    for record in read(BEFORE / "capacity.json")["rows"]:
        observed = roles[record["role"]][record["profile"]]
        assert record["engine"] == pair[record["role"]]["engine_sha256"]
        assert observed["required"] == record["memory"]["checks"]["before_allocations"]["required_bytes"]
        for key in ("projection", "capabilities", "identity", "capacity", "configuration"):
            assert checksum(observed[key])
    for role in roles.values():
        assert role["primary"]["required"] > role["light"]["required"]
        for key in ("identity", "capabilities"):
            assert role["primary"][key] == role["light"][key]
    for name in ("primary", "light"):
        left, right = (r[name] for r in roles.values())
        assert left["identity"] != right["identity"] and left["projection"] != right["projection"]
        assert left["capacity"] == right["capacity"] and left["required"] == right["required"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    verify()
    print("Verified four projections, the retained control identity and bounded rejection records.")
