"""Verify the stage receipts without touching a service or a GPU."""
from pathlib import Path
import hashlib
import json
import re

if not __debug__:
    raise SystemExit('Assertions required')


def read(name):
    return json.loads((Path(__file__).resolve().parent/name).read_bytes())


def check_lease(row, success):
    assert row['status'] == ('COMPLETED' if success else 'COMMAND_FAILED')
    assert (row['child_returncode'] == 0) is success
    assert row['compute_backend'] == 'nvml' and not row['performance_acceptance']
    assert row['released'] and row['lease_inherited_by_child']
    worker = row['nvml_session']
    assert worker['status'] == 'OK' and worker['worker_reaped'] and not worker['worker_returncode']
    assert worker['completed_queries'] == worker['queries'] > 0


def check_business(row, roles, sealed):
    check_lease(row, True)
    result = row['result']
    assert result['model_starts'] == 2 and result['revoked'] == 401
    assert result['roles'] == roles and result['inherited'] == result['sealed'] == sealed
    assert all(result[k] for k in ['observer_replaced', 'retired', 'terminal', 'stopped'])
    expected = dict(model=2, gateway=2, controller=2)
    assert result['generations'] == expected
    assert result['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)] * 2
    stages = result['stages']
    assert all(not (s[4] and (s[6] or s[7])) for s in stages)
    assert any(s[4] and s[5] == 'primary' and not s[9] for s in stages)
    assert any(s[6] and s[5] == 'primary' and s[8] == 1 for s in stages)
    assert any(s[4] and s[5] == 'fallback' and s[1:4] == [2]*3 for s in stages)
    assert stages[-1] == ['QUARANTINED', 2, 2, 2, False, 'fallback', False, True, 2, True]
    assert row['postflight'] == dict(stopped=True, starts=2, clean=True,
        usage='sealed' if sealed else 'active', inherited=sealed, terminal=True,
        role=roles[1], first=roles[0], completed=expected)


host = read("host.json")
business = read("business.json")
names = {"q4t", "q4t-guardian", "q4t-resource-enter", "q4t-resource-control",
         "q4t-cuda-probe", "q4t-device-control", "q4t-ingress"}
assert host["same_engine"] and host["inventory"] == 42 and host["sources"] == 124
assert host["options_rejected"] == ["LEGACY_SERVICE=ON", "NATIVE_TLS=OFF"]
assert set(host["rejected"]) == names | {"unknown digest", "replace", "missing digest",
    "alias", "manifest", "self approval", "extra executable", "extra directory",
    "nonprivate", "hard link", "symlink", "source changed", "partial", "serve", "local init"}
assert set(host["needed"]) == names
assert set(host["programs"]) == {"bin/" + k for k in names}
assert re.fullmatch("[0-9a-f]{64}", host["packager"])
for name, libs in host["needed"].items():
    assert libs and re.fullmatch("[0-9a-f]{64}", host["programs"]["bin/"+name])
    for lib in libs:
        assert (re.fullmatch(r"(?:lib(?:c|m|rt|dl|pthread|gcc_s|stdc\+\+)|ld-linux-[\w-]+)\.so\.\d+", lib)
                or (name == "q4t-cuda-probe" and re.fullmatch(r"libcudart\.so\.\d+", lib)))
data = dict(format="q4t-managed-control-v1", entry="bin/q4t", tls=True, files=host["programs"])
payload = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
assert hashlib.sha256(payload.encode()).hexdigest() == host["digest"] == business["control_manifest_sha256"]
check_business(business, ["gateway", "gateway"], True)
assert business["result"]["publications"] == [4, 6, 8]
assert all(business["result"][k] for k in (
    "legacy_inputs_match", "history_preserved", "protected_unchanged"))
prior = read("../native-release-20261227/business.json")
for key in ("versions", "installation"):
    assert business[key] == prior[key]
assert business["generation"] == read("../native-release-20261227/generation.json")["result"]
assert host["programs"]["bin/q4t"] != prior["programs"]["q4t"]
assert host["programs"]["bin/q4t-resource-enter"] != prior["programs"]["q4t-resource-enter"]
print("PASS standalone control assembly, device comparison, takeover and stopped rollback")
followup = read("recheck.json")
for row in followup.values():
    assert row["needed"] == host["needed"] and row["sources"] == host["sources"]
    assert set(row["rejected"]) == set(host["rejected"]) | {
        "nested kit", "nested bin", ".q4t-publication", "service-deployment.json"}
    assert set(row["programs"]) == set(host["programs"])
    payload = json.dumps(dict(data, files=row["programs"]), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256((payload + "\n").encode()).hexdigest() == row["digest"]
    assert re.fullmatch("[a-f0-9]{64}", row["packager"])
assert followup["ninja"]["programs"] == host["programs"]
assert followup["ninja"]["packager"] != host["packager"]
print("PASS control package destination checks with Ninja and Unix Makefiles")
