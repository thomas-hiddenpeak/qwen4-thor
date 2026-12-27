"""Check engine staging, historical compatibility and the failed link gate."""
from pathlib import Path
import hashlib
import json
import re

if not __debug__:
    raise SystemExit("Assertions required")
here = Path(__file__).resolve().parent
row = json.loads((here / "host.json").read_bytes())
assert row["arch"] == "aarch64" and "Thor" in row["model"]
assert row["inventory"] == 42 and row["registration"] == "rev796 STOPPED"
engine = row["engine"]
selection = engine["selection"]
assert set(selection) == {"profile", "engine_sha256", "files"}
assert selection["profile"] == "q4t-live-workers-v1"
assert set(selection["files"]) == {"q4t-live-sip", "q4t-live-webrtc", "q4t-sip-media"}
assert selection["files"]["q4t-live-sip"] == json.loads(
    (here.parent / "native-sip-20261227/host.json").read_bytes())["signal_sha256"]
previous = json.loads((here.parent / "native-flac-20261227/business.json").read_bytes())
assert previous["status"] == "COMPLETED" and previous["child_returncode"] == 0
assert selection["engine_sha256"] == previous["programs"]["q4t"] == previous["result"]["engine"]
assert row["gate_images"] == {"q4t": selection["engine_sha256"], **selection["files"]}
assert set(row["missing_inputs"]) == {
    "q4t_live_sip", "q4t_sip_media", "q4t_live_webrtc",
    "Q4T_ENABLE_NATIVE_TLS", "Q4T_ENABLE_XGRAMMAR"}
for rejected in row["missing_inputs"].values():
    assert rejected == ["q4t_engine_pack", "q4t_strict_engine_links", "q4t-engine-inputs"]
raw = json.dumps(selection, sort_keys=True, separators=(",", ":")) + "\n"
assert hashlib.sha256(raw.encode()).hexdigest() == engine["manifest"]
assert row["candidate"] == dict(manifest_sha256=engine["manifest"], model_actions=False,
                                deployment_authorized=False)
assert row["missing"] == "q4t_live_webrtc" and row["export_rejections"] == 4
assert set(row["strict_failures"]) == set(selection["files"])
for name, rejected in row["strict_failures"].items():
    assert rejected in engine["needed"][name] and rejected.startswith(("libssl", "libgst"))
assert "libcrypto.so.3" in engine["needed"]["q4t-live-sip"]
for name in ["q4t", *selection["files"]]:
    for reason in ("missing", "altered", "alias", "mixed", "self-repin"):
        assert reason+" "+name in engine["rejected"]
assert len(set(engine["rejected"])) == 32
control = row["control"]
assert len(set(control["rejected"])) == 26
assert row["previous"] == dict(
    manifest_sha256="350b7e1fd08b72d1a87f8b53728bf06a0828e295736c0e67311b5659dafa5c40",
    model_actions=False, deployment_authorized=False)
old = json.loads((here.parent / "native-control-kit-20261227/host.json").read_bytes())
assert control["programs"].keys() == old["programs"].keys()
assert [p for p, h in control["programs"].items()
        if old["programs"][p] != h] == ["bin/q4t-cuda-probe"]
assert row["probe_changed_bytes"] == 4
assert set(engine["packager_needed"]) <= {
    "libstdc++.so.6", "libm.so.6", "libgcc_s.so.1", "libc.so.6", "ld-linux-aarch64.so.1"}
for digest in [engine["packager"], control["packager"], *selection["files"].values()]:
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
print("Engine stage verified. Native release is blocked by three worker link checks.")
