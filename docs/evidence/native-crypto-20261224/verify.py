"""Check sanitized records for the application crypto migration."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_text())


if not __debug__:
    raise SystemExit("Enable assertions")
c, b, lease = map(read, ("checks.json", "business.json", "lease.json"))
assert len(c["initial_pass"]) == 286 and len(c["initial_fail"]) == 13
assert sorted(c["initial_fail"]) == sorted(c["corrected_fixture_pass"])
cases = c["initial_pass"] + c["corrected_fixture_pass"] + c["new_pass"]
assert len(cases) == len(set(cases)) == 302
assert len(set(c["gateway_pass"])) == 21
assert c["rows"] == 261 and set(c["comparison"]) == {
    "reference", "old", "armc1", "portablec1", "asan"}
assert set(c["comparison"].values()) == {
    "c7fd352ec474a34d4f4403ada6142b96cc1c5d74d915712598e01bba833456b2"}
replay = c["public_replay"]
assert replay["source"] == hashlib.sha256((root / "interop.cpp").read_bytes()).hexdigest()
assert replay["source"] != c["inputs"]["interop.cpp"]
assert replay["rows"] == c["rows"] and replay["result"] == c["comparison"]["reference"]
assert set(c["isolated"]) == {"q4t-ingress", "q4t_service_cli_fixture"}
assert c["registered"] == dict(revision=796, automatic_start=False,
                               state="STOPPED", desired="STOPPED", unchanged=True)
assert c["programs"]["q4t"] == b["binary"]
assert c["programs"]["q4t-guardian"] == b["guardian"]
assert set(b["openssl_mapped"]) == {
    "ready", "socket_case", "upload_case", "encrypted", "after"}
for roles in b["openssl_mapped"].values():
    assert roles == dict(guardian=False, journal=False, controller=False, model=False)
assert b["socket"] == dict(upgrade=101, accept=True, close=True)
assert b["upload"] == dict(part=200, complete=200, matched_bytes=3, readback=200)
assert b["passed"] and b["first_correct"] and b["follow_correct"]
assert b["plain"] == "42" and b["seals"] == 1 and b["matched_tokens"] == 183
assert not b["case_errors"] and b["live_recheck"]
assert [x["name"] for x in b["requests"]] == [
    "ready", "config", "caps", "upload", "complete", "sealed", "count",
    "opened", "changed", "plain"]
for req in b["requests"]:
    if req["name"] == "changed":
        assert req["code"] == 400
        assert req["error"]["code"] == "invalid_encrypted_content"
    else:
        assert req["code"] == 200
assert b["generations"] == dict(controller=1, model=1)
assert b["desired"] == b["state"] == "STOPPED"
assert b["stop_durable"] and b["cleanup_confirmed"] and b["exit_code"] == 0
assert b["roles_exited"] and b["port_closed"]
destroyed = b["server_destroyed"]
assert not destroyed["poisoned"]
assert all(destroyed[k] == 0 for k in (
    "charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes",
    "entries", "contract_failures", "backend_failures"))
assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
assert lease["released"] and lease["lease_inherited_by_child"]
monitor = lease["nvml_session"]
assert monitor["status"] == "OK" and monitor["worker_reaped"]
assert monitor["queries"] == monitor["completed_queries"] == 41
print("PASS application crypto, interop, Thor business and cleanup")
