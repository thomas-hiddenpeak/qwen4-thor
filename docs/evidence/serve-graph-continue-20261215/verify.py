"""Check the original red/green tests and the affected Thor source boundaries."""
from pathlib import Path
import hashlib
import json
import re

stage = Path(__file__).resolve().parent
root = stage.parents[2]
read = lambda p: (stage / p).read_text()
host = json.loads(read("thor.json"))
assert host["arch"] == "aarch64" and "Thor" in host["model"]
assert host["registered_revision"] == 784
for counter in ("model_starts", "live_accounts", "external_requests",
                "device_registration_changes"):
    assert host[counter] == 0

release = json.loads(read("../serve-runtime-safety-release-20261215/issued.json"))
assert release["runtime_source"] == host["runtime_source"]
assert release["publication"]["engine"] == host["primary_engine"]
assert set(host["registered"]) == {"primary", "fallback"}
for role, captured in host["registered"].items():
    assert captured["package"] == release["publication"][role]
    assert len(captured["original_sources"]) == 5
    assert captured["original_sources"] == host["registered"]["primary"]["original_sources"]
    for path, digest in captured["original_sources"].items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() != digest
assert host["tests"]["before"] != host["tests"]["after"]
for role, log in (("before", "before-build.log"), ("after", "final-build.log")):
    lines = read(log).splitlines()
    assert lines[0].endswith(host["primary_server_library"])
    assert lines[-1] == "OK " + host["tests"][role]
    assert not any("warning:" in line or "error:" in line for line in lines)
assert {p.relative_to(root).as_posix()
        for p in (root / "src/server").glob("mcp_provider*.cpp")} <= set(host["replaced_units"])

failed = [
    "mcp_graph_repeated_target_cannot_be_resealed_as_a_new_page",
    "mcp_graph_outlook_raw_top_already_bounds_the_current_reply",
    "mcp_graph_outlook_invalid_top_never_issued_or_fetched",
    "mcp_graph_search_never_returns_an_unusable_offset",
]
before = read("before.log")
assert re.findall(r'^\[FAIL\] (\w+)$', before, re.M) == failed
assert before.endswith("4 tests, 0 passed, 4 failed, 0 skipped\n")
source = (root / "tests/server_mcp_provider_test.cpp").read_text()
names = re.findall(r"Q4T_TEST\(\s*(mcp_graph_\w+)\s*\)", source)
assert len(names) == len(set(names)) == 50
assert set(failed + [
    "mcp_graph_empty_page_can_advance_with_exact_opaque_bytes",
    "mcp_graph_sealed_page_respects_both_limits",
]) <= set(names)
assert read("all.log").splitlines() == [
    *("[PASS] " + name for name in names),
    "50 tests, 50 passed, 0 failed, 0 skipped",
]
inventory = json.loads(read("inventory.json"))
assert inventory["inventory_current"] and not inventory["errors"]
assert inventory["mutation_checks"] == 41
print("Graph on Thor: 4 failures reproduced, 50 targeted tests passed, no external accounts")
