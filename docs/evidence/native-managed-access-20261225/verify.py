"""Check the redacted Thor host records without opening deployment state."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent


def read(name):
    return json.loads((d / name).read_bytes())


r = read('device.json')
prior = read('../native-managed-limits-20261225/device.json')
for key in ('revision', 'unchanged', 'operation', 'result', 'cases', 'arch',
            'model', 'direct', 'test_path', 'selection', 'outer', 'custody',
            'deployment', 'profile_runtime', 'profile_health'):
    assert r[key] == prior[key], key
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['revision'] == 796 and r['result']['desired'] == 'STOPPED'
assert r['unchanged'] and r['files'] == 42
assert not r['model_starts'] and not r['registration_changed']
assert not r['registered_controller_switched'] and r['service_contracts']
assert r['original_tests'] == 23 and r['access_cpp'] == 8
assert r['access'] == dict(
    configured=True, revision=0, clients=2, active_keys=2, revoked_clients=0,
    sha256='709bff2cf21755a681ade52443a08b4e7f8e5e0ee862aa85b788648293a8ad64',
    history_keys=2, credential_values_redacted=True,
    format='q4t-managed-access-v1')
assert set(r['programs']) == set(prior['programs'])
assert set(r['cli']) == {'native_contracts', 'q4t-guardian', 'unstructured_cli',
                         'q4t-resource-control'}
for value in [*r['programs'].values(), *r['cli'].values(),
              r['checker'], r['fixture']]:
    assert re.fullmatch('[a-f0-9]{64}', value)
tests = read('cases.json')
assert tests['counts'] == dict(fixtures=12, gateways=13, http=55, inspections=5,
                               rejected=13, writes=148)
assert tests['limits'] == read('../native-managed-limits-20261225/cases.json')['counts']
assert tests['handoff'] == read('../native-usage-handoff-20261225/cases.json')['counts']
assert len(tests['previous_failures']) == 3
assert len(tests['groups']) == 12
for prefix in ('HTTP auth', 'same live policy', 'lost publication',
               'changed owner', 'delayed status', 'pre-deadline query', 'truncated worker',
               '4096 historical', 'read-only refusal', 'legacy reader',
               'conflicting revision', 'eleven malformed'):
    assert sum(line.startswith(prefix) for line in tests['groups']) == 1
print('PASS v28 client access, native gateway, revocation and offline inspection')
