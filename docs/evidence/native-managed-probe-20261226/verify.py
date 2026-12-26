"""Check the scoped control, CUDA helper and CPU fixture receipts offline."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
reference = read('../native-managed-faults-20261226/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'arch', 'model', 'direct', 'registration_changed', 'model_starts', 'launch_cases'):
    assert device[key] == reference[key]
assert device['result']['desired'] == 'STOPPED' and device['revision'] == 796
assert not device['registration_changed'] and device['model_starts'] == 0
assert device['process_tests'] == 19 and device['launch_cases'] == 27
assert device['prior_fixture_mismatch'] == 'identity_invalid'
assert set(device['programs']) == set(reference['programs']) | {'q4t-cuda-probe'}
lease = device['lease']
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['released'] and lease['lease_inherited_by_child']
assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
monitor = lease['nvml_session']
assert monitor['worker_reaped'] and monitor['worker_returncode'] == 0
assert monitor['status'] == 'OK' and monitor['queries'] == monitor['completed_queries'] > 0

runs = read('sessions.json')
prior = read('../native-managed-faults-20261226/sessions.json')
cpu, real = runs.pop('cpu'), runs.pop('device')
assert real['programs'] == cpu['programs']
assert real['programs']['q4t-ingress'] == device['programs']['q4t-ingress']
assert 0 < real['elapsed_seconds'] < 55 and 0 < cpu['elapsed_seconds'] < 160
for digest in [*device['programs'].values(), *real['programs'].values(), cpu['helper'],
               real['helper'], device['process_adapter'], device['input_adapter']]:
    assert re.fullmatch('[a-f0-9]{64}', digest)
assert real['package_manifest'] == read('../native-managed-input-20261226/packages.json')['primary']['manifest']
assert real['helper'] != cpu['helper'] and cpu['package_manifest'] is None
for name in ('baseline', 'budgets', 'watch'):
    assert runs[name]['programs'] == real['programs']
    for group in (runs, prior):
        row = group[name]
        row.pop('programs')
        elapsed = row.pop('elapsed_seconds')
        if name == 'budgets':
            assert 120 <= elapsed < 200
        else:
            assert 0 < elapsed < 100
        if name == 'baseline':
            assert 0 < row['normal'].pop('recovery_seconds') < 60
assert runs == prior

cases = cpu['results']
assert set(cases) == {'ok', 'malformed', 'oversized', 'empty', 'exit', 'numerical',
                      'timeout', 'stop', 'defer', 'identity', 'ecc', 'mutated', 'post', 'replace'}
assert real['results'] == {'real': cases['ok']}
for name, row in cases.items():
    assert row['sealed'] and row['preserved_client_totals'] and row['stop'] and row['retired']
    assert row['success'] is (name == 'ok')
    assert row['controller'] == (2 if name == 'replace' else 1)
    assert row['permit'] == (0 if name == 'identity' else 1)
    reason = {'identity': 'identity_invalid', 'mutated': 'identity_invalid',
              'ecc': 'device_failure'}.get(name)
    assert row['quarantine'] == reason
    assert row['generations'] == prior['baseline']['normal']['generations'][:2 if name == 'ok' else 1]
review = read('review.json')
assert review['first'] == 'ca3a5f782e97ee09464e480969a6fb1a07018ce2'
assert review['pre_fix_quarantine'] == {'late-ecc': None, 'late': None,
                                        'invalid-ecc': 'device_failure'}
updated = review['cpu']
assert 0 < updated['elapsed_seconds'] < 160 and updated['package_manifest'] is None
assert updated['programs']['peer'] == cpu['programs']['peer']
assert updated['programs']['q4t-ingress'] == cpu['programs']['q4t-ingress']
assert updated['helper'] != cpu['helper']
guardians = {review['prior_reproducer'], updated['programs']['q4t-guardian'],
             cpu['programs']['q4t-guardian']}
assert len(guardians) == 3
assert all(re.fullmatch('[0-9a-f]{64}', x) for x in (*guardians, updated['helper']))
assert updated['results'] == dict(cases, **{'late': cases['timeout'],
                                            'late-ecc': cases['ecc'],
                                            'invalid-ecc': cases['malformed']})
print('PASS one CUDA probe under lease, 17 probe scenarios, 17 session regressions and 19 process tests')
