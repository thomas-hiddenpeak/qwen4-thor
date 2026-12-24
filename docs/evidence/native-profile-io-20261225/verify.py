"""Check published recovery decisions and independent release bindings."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Enable assertions")
root = Path(__file__).resolve().parent


def load(name):
    return json.loads((root / name).read_bytes())


cases = load("cases.json")
device = load("device.json")
assert device["arch"] == "aarch64" and "Thor" in device["model"]
assert device["state"] == "STOPPED" and device["observed_revision"] == 796
assert not any(device[k] for k in ["automatic_start", "registration_changed",
                                   "interpreter_search_path", "model_starts"])
assert set(device["programs"]) == set(device["direct_links"]) == {
    "q4t", "q4t-guardian", "q4t-ingress"}
for digest in [*device["programs"].values(), cases["test_program_sha256"],
               *cases["drivers"].values()]:
    assert re.fullmatch("[0-9a-f]{64}", digest)
checked = device["verification"]
assert checked["unchanged"] and checked["selection"] == dict(
    format="q4t-profile-selection-v2", revision=198, selected="primary", pending=False,
    launch_profile="primary", switches_retained=0, receipts=128)
assert {k for k, status in checked["cases"].items() if status == 0} == {
    "primary standalone", "primary selection", "retained standalone", "fallback standalone"}
assert {k for k, status in checked["cases"].items() if status == 1} == {
    "primary wrong-service", "primary missing-id", "primary missing-directory",
    "primary duplicate", "primary noncanonical", "primary write-option",
    "retained selection", "fallback selection"}
assert len(checked["cases"]) == 12
assert len(cases["host"]) == 11 and len(cases["installed_copy"]) == 3
assert "124+4 receipts" in cases["installed_copy"][0]
assert "identity swap rejected" in cases["installed_copy"][1]
assert "unchanged" in cases["installed_copy"][2]
assert len(cases["runtime"]) == 7
for row, key in zip(cases["runtime"], ["exact replay", "two-second deadline",
        "directory substitution", "post-reap", "interrupts promotion", "second durable",
        "without granting downtime credit"]):
    assert key in row
assert len(cases["contracts"]) == 12
assert sum(s.startswith("migrated receipt replay") for s in cases["contracts"]) == 2
assert [x for x in cases["contracts"] if x.startswith("comparisons")] == [
    "comparisons 344 rejections 134", "comparisons 138 rejections 41"]
bindings = load("../native-profiles-20261224/bindings.json")
issued = load("../serve-tool-summary-continuity-20261223/packages.json")
issued["retained"] = load("../serve-combined-delivery-20261217/packages.json")["primary"]
assert set(issued) == set(bindings) == {"primary", "fallback", "retained"}
for role, pin in issued.items():
    actual = bindings[role]
    for key in ["manifest_sha256", "ingress_sha256", "capacity_qualification"]:
        assert actual[key] == pin[key]
    assert actual["engine_sha256"] == pin["binary"] != device["programs"]["q4t"]
    assert actual["model_inventory"]["model_assets"] == pin["model_assets"]
    for name in ["primary", "light"]:
        assert actual[name]["qualification"]["evidence_sha256"] == pin["profile_sha256"][name]
print("PASS asynchronous selection journal, v1/v2 comparisons and three independently pinned pairs")
