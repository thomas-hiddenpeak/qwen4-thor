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
prior = read('../native-managed-usage-20261225/device.json')
for key in ('revision', 'unchanged', 'operation', 'result', 'cases', 'arch',
            'model', 'direct', 'test_path', 'selection', 'outer', 'custody',
            'deployment', 'profile_runtime', 'profile_health'):
    assert r[key] == prior[key], key
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['revision'] == 796 and r['result']['desired'] == 'STOPPED'
assert r['unchanged'] and r['files'] == 39
assert not r['model_starts'] and not r['registration_changed']
assert not r['registered_controller_switched'] and r['service_contracts']
assert r['original_tests'] == 28
assert r['limits'] == dict(
    configured=True, policy_version=3, revision=2, clients=2,
    sha256='91d149c374453a7f87497e75bdab666bc736bc47e26645a2de6e263554f63966',
    fair_queue=True, quota_clients=2, credential_values_redacted=True,
    format='q4t-managed-limits-v1')
assert set(r['programs']) == set(prior['programs'])
assert set(r['cli']) == {'native_contracts', 'q4t-guardian', 'unstructured_cli',
                         'q4t-resource-control'}
for value in [*r['programs'].values(), *r['cli'].values(), r['reference'],
              r['checker'], r['fixture']]:
    assert re.fullmatch('[a-f0-9]{64}', value)
tests = read('cases.json')
assert tests['counts'] == dict(backends=25, faults=3, fixtures=18, inspections=5,
                               rejected=13, updates=161)
assert tests['usage'] == read('../native-managed-usage-20261225/cases.json')['counts']
assert tests['handoff'] == read('../native-usage-handoff-20261225/cases.json')['counts']
assert len(tests['previous_failures']) == 6
assert len(tests['groups']) == 18
for suffix in ('cached', 'in flight'):
    assert any(row.startswith('commit after the last pre-deadline poll') and
               row.endswith(suffix) for row in tests['groups'])
for prefix in ('64 clients', 'no premature usage or duplicate publication after policy-lost',
               'no premature usage or duplicate publication after policy-hash',
               'active policy survives', 'parked startup', 'service, credential',
               'excessive aggregate', 'revised limits during the Guardian window',
               'skipped aligned', 'mixed predecessor', 'unaligned single-step',
               'v3 update after downgrade', 'supplied historical pair',
               'two committed revisions', 'conflicting prefix', 'original 128-receipt'):
    assert sum(line.startswith(prefix) for line in tests['groups']) == 1
print('PASS v28 limits, publication, recovery, live updates and offline inspection')
