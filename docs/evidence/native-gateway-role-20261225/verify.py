"""Verify the redacted receipts without reading any installation files."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Require assertions')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


r = read('device.json')
prior = read('../native-managed-access-20261225/device.json')
for name in ('arch', 'model', 'direct', 'test_path', 'revision', 'files',
             'unchanged', 'operation', 'result', 'cases', 'access'):
    assert r[name] == prior[name], name
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['revision'] == 796 and r['files'] == 42 and r['unchanged']
assert r['result']['state'] == r['result']['desired'] == 'STOPPED'
assert not r['model_starts'] and not r['registered_controller_switched']
assert not r['registration_changed']
assert r['original_tests'] == 21 and r['native_admission'] == 4 and r['host_contracts'] == 2
assert r['plan'] == dict(package=28, run=4, policy=2, clients=2, tls=False,
                         matched=['policy', 'access', 'backend', 'primary', 'light'])
assert set(r['programs']) == set(prior['programs'])
assert set(r['cli']) == {*prior['cli'], 'managed_gateway_plan', 'managed_access_contracts'}
for digest in [*r['programs'].values(), *r['cli'].values(), r['compat']]:
    assert re.fullmatch(r'[a-f0-9]{64}', digest)
t = read('cases.json')
assert t['access'] == read('../native-managed-access-20261225/cases.json')['counts']
assert t['counts'] == dict(actors=25, gateways=9, groups=8, http=73, models=10, rejected=16)
assert t['guardian'] == dict(gateway_generations=2, cpu_models=1, http=5,
                             same_controller=True, stopped=True, lease_free=True,
                             real_model=False, private_cpu_lease=True)
assert len(t['previous_failures']) == 4 and len(t['groups']) == 8
for prefix in ('dynamic actor', 'per-request Guardian', 'initial quota',
               'primary to light', 'health, protocol', 'refused private',
               'verified TLS', 'orderly retirement'):
    assert sum(x.startswith(prefix) for x in t['groups']) == 1
print('PASS native gateway role, per-request admission and v28 Guardian recovery')
