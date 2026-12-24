"""Cross-check the scoped SIP worker receipts without loading any libraries."""
import json
from pathlib import Path

if not __debug__:
    raise SystemExit("Enable assertions")
root = Path(__file__).resolve().parent
host = json.loads((root / "device.json").read_bytes())
cases = json.loads((root / "results.json").read_bytes())
assert host["arch"] == "aarch64" and "Thor" in host["model"]
assert host["model_starts"] == 0
assert host["latest_registration"] == ["service STOPPED STOPPED 796 stable False", "unchanged"]
assert host["programs"]["q4t"] != host["registered_engine_sha256"]
assert cases["worker"] == host["programs"]["q4t-sip-media"]
assert set(host["strict_checks"]) == {
    f"-- Native {name} direct ELF dependency check passed"
    for name in ("guardian", "ingress", "engine")}
assert not any(host[k] for k in ("unexpected_interpreter_calls", "old_header_in_system",
                                  "srtp_dynamic_symbols", "former_cmake_options"))
assert host["inventory"]["inventory_current"] and not host["inventory"]["errors"]
modules = set(host["runtime_modules"])
assert len(host["direct"]) == 9 and len(host["closure"]) == 32
assert set(host["direct"]) | set(host["closure"]) | set(host["plugins"]) == modules
assert not any(s in lib for lib in modules for s in
               ("srtp", "python", "libcrypto", "libssl", "libcuda"))
assert len(set(cases["traced"])) == host["loader_runs"] == 4
assert set(cases["traced"]) <= set(cases["peer"])
assert len(set(cases["peer"])) == 19
assert cases["standalone"] == "test_srtp_control_then_key_rotation_and_rollover"
assert cases["thor_summary"][0].startswith("Ran 20 tests") and cases["thor_summary"][-1] == "OK"
assert set(cases["interop"]) == {"arm", "portable", "san"}
assert set(cases["interop"].values()) == {"PASS 2630 packets, 47142 checks"}
assert len(cases["shared"]) == 4 and len(set(cases["shared"].values())) == 1
assert cases["application"] == "302 tests, 302 passed, 0 failed, 0 skipped"
assert len(set(cases["gateway"])) == 21
review = cases["review"]
assert review["first_worker"] != cases["worker"] and review["rotation_sources"] == 34
assert review["delayed_on_prior"] and review["delayed_on_first"]
assert review["rotation_before"].endswith("after 2 comparisons")
assert "test_split_clocks_receive_reports_before_sending" in cases["peer"]
sources = json.loads((root / "sources.json").read_bytes())
assert [sources[k] for k in ("legacy", "ticket", "current")] == [75, 86, 114]
assert sources["snapshot_match"] and len(sources["verified_parents"]) == 3
assert len(set(sources["observed"])) == 103 and len(set(sources["additions"])) == 28
assert set(sources["additions"]) <= set(sources["observed"])
assert "src/server/crypto_blocks.h" in sources["additions"]
assert sources["packaging"][0].startswith("Ran 55 tests") and sources["packaging"][-1] == "OK"
print("PASS SIP media, packet interoperability, application, gateway and loader records")
