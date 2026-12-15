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
    assert len(captured["original_sources"]) == 8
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

failed = ["mcp_google_full_page_token_survives_native_http",
          "mcp_provider_rejects_unusable_continuations"]
before = read("before.log")
assert re.findall(r'^\[FAIL\] (\w+)$', before, re.M) == failed
assert before.endswith("2 tests, 0 passed, 2 failed, 0 skipped\n")
source = (root / "tests/server_mcp_provider_test.cpp").read_text()
names = re.findall(r"Q4T_TEST\(\s*(\w+)\s*\)", source)
assert len(names) == len(set(names)) == 111
assert set(failed + ["mcp_google_page_token_keeps_origin_and_wire_limits",
                     "mcp_dropbox_full_cursor_and_terminal_null"]) <= set(names)
assert read("all.log").splitlines() == [
    *("[PASS] " + name for name in names),
    "111 tests, 111 passed, 0 failed, 0 skipped",
]
inventory = json.loads(read("inventory.json"))
assert inventory["inventory_current"] and not inventory["errors"]
print("Thor native MCP page tests: 2 failures reproduced, 111 passed, no live accounts")
