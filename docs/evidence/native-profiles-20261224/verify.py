"""Cross-check the offline v28 import against the original release pins."""
from pathlib import Path
import json
import re

if not __debug__:
    raise SystemExit("Enable assertions")
root = Path(__file__).resolve().parent


def load(relative):
    return json.loads((root / relative).read_bytes())


pairs = load("bindings.json")
original = load("../serve-tool-summary-continuity-20261223/packages.json")
observed = load("device.json")
cases = load("cases.json")
assert observed["arch"] == "aarch64" and "Thor" in observed["model"]
assert observed["observed_revision"] == 796 and observed["state"] == "STOPPED"
assert not observed["registration_changed"] and not observed["automatic_start"]
assert not observed["interpreter_search_path"] and observed["model_starts"] == 0
assert set(pairs) == {"primary", "fallback", "retained"}
assert set(observed["previous_validator"]) == {s + " original accepted" for s in pairs}
assert set(observed["programs"]) == set(observed["direct_links"]) == {
    "q4t", "q4t-guardian", "q4t-ingress"}
assert len(cases["host"]) == 11 and all(x["matched"] for x in cases["inventory"])
assert set(cases["replacement"]) == {
    "bin/q4t-ingress", "profile-primary.json", "profile-light.json", "engine", "bundle"}
assert list(cases["inputs"].values()).count("rejected") == 70
assert {n for n, result in cases["inputs"].items() if result == "accepted"} == {
    "private copy", "restored"}
assert len(cases["inputs"]) == 72
assert pairs["retained"]["manifest_sha256"] == (
    "6ae09ff54976425320b7d548e0f9e789d5fa75fd1d7a6a247a00fdb6c4b81c44")
for name, row in pairs.items():
    assert row["format"] == "q4t-profile-bindings-v1"
    assert not any(row[k] for k in ("business_requalified", "launch_authorized", "model_actions"))
    assert row["engine_sha256"] != observed["programs"]["q4t"]
    assert row["model_inventory"] == pairs["primary"]["model_inventory"]
    for key in ["engine_sha256", "policy_sha256", "registry_sha256",
                "capacity_qualification", "decision_sha256", "ingress_sha256"]:
        assert re.fullmatch("[0-9a-f]{64}", row[key])
    if name in original:
        anchor = original[name]
        for key in ["manifest_sha256", "ingress_sha256", "capacity_qualification"]:
            assert row[key] == anchor[key]
        assert row["engine_sha256"] == anchor["binary"]
        assert row["model_inventory"]["model_assets"] == anchor["model_assets"]
    first, second = [row[k]["qualification"] for k in ("primary", "light")]
    for profile, q in [("primary", first), ("light", second)]:
        assert q["profile"] == profile
        if name in original:
            assert q["evidence_sha256"] == original[name]["profile_sha256"][profile]
    for key in ("record_format", "live_acceptance_sha256"):
        assert row["primary"][key] == row["light"][key]
    for key in ("identity_sha256", "capabilities_sha256"):
        assert first[key] == second[key]
    assert first["evidence_sha256"] != second["evidence_sha256"]
    assert first["capacity_sha256"] != second["capacity_sha256"]
    assert first["startup_required_bytes"] > second["startup_required_bytes"] > 0
print("PASS three installed profile pairs and offline rejection checks")
