"""Check the sanitized host receipts without accessing the device."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
previous = '../native-managed-input-20261226/'
prior = read(previous + 'device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'arch', 'model', 'direct', 'registration_changed', 'model_starts', 'launch_cases'):
    assert device[key] == prior[key]
assert device['files'] == 42 and device['unchanged'] and device['revision'] == 796
assert device['arch'] == 'aarch64' and 'Thor' in device['model']
assert device['result']['state'] == device['result']['desired'] == 'STOPPED'
assert not device['registration_changed'] and device['model_starts'] == 0
assert device['storage'] == ['tmpfs', 'nvme']
assert device['journal'] == [512, 205] and device['runtime'] == 7
assert device['review_regression'] == 'pending promotion resumed primary instead of light in d49d41f72'
assert device['deployment'] == dict(comparisons=19, fixtures=14, rejections=87, starts=2)
packages = read(previous + 'packages.json')
assert sum(len(p['cases']) for p in packages.values()) == device['launch_cases'] == 27
assert device['published'] == dict(
    publication=796, deployment=401, journal=802, profile=198, selected='primary',
    shared_locks=[5, 0, 5, 0], unchanged=True,
    cases=['accepted', 'swapped-directory', 'change-before-exec', 'ambiguous',
           'wrong-generation', 'wrong-migration', 'change-preflight', 'retarget',
           packages['fallback']['manifest'],
           packages['retained']['manifest']])
assert set(device['programs']) == set(prior['programs']) and len(device['direct']) == 5
assert set(device['fixtures']) == {
    'managed_inputs', 'managed_selection', 'custody_contracts', 'selection_contracts',
    'profile_runtime_contracts'}
session = read('session.json')
assert session['programs']['q4t-ingress'] == device['programs']['q4t-ingress']
for sha in [*device['fixtures'].values(), *device['programs'].values(),
            *session['programs'].values()]:
    assert re.fullmatch('[0-9a-f]{64}', sha)
original = read(previous + 'session.json')
for row in (session, original):
    row.pop('programs')
    assert 0 < row.pop('elapsed_seconds') < 100
    assert 0 < row['normal'].pop('recovery_seconds') < 60
assert session == original and not session['real_engine']
print('PASS published selection, temporary read locks, journal and session regressions')
