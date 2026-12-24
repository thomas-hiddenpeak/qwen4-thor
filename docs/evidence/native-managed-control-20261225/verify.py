"""Check the redacted device and operator receipts without running a service."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


current = read(d/'device.json')
prior = read(d.parent/'native-intent-20261225/device.json')
control = read(d/'control.json')
assert current['arch'] == 'aarch64' and 'Thor' in current['model']
assert not current['registration_changed'] and not current['model_starts']
assert current['operation'] == 'managed-status' and current['revision'] == 796
assert current['files'] == 33 and current['unchanged']
assert current['result'] == dict(
    state='STOPPED', desired='STOPPED', owner='none', live_control=False,
    business_ready=False, stop_durable=True, cleanup_confirmed=True,
    reconciliation_required=False, revision=0, outer_revision=1,
    charged_total=0, protected=False, quarantined=False)
assert current['test_path'] == '/nonexistent'
assert current['host'] == 'native_service_contracts'
for field in ('core', 'deployment', 'custody', 'compat_guardian', 'direct'):
    assert current[field] == prior[field]
assert current['intent'] == prior['counts']
assert current['outer'] == [448, 69]
assert set(current['programs']) == set(prior['programs'])
for digest in [current['fixture'], *current['programs'].values()]:
    assert re.fullmatch(r'[a-f0-9]{64}', digest)
for exe in ('q4t-ingress', 'q4t-resource-control'):
    assert current['programs'][exe] == prior['programs'][exe]
assert control['entry_pin'] == current['programs']['q4t']
assert control['guardian_pin'] == current['programs']['q4t-guardian']
assert control['counts'] == dict(calls=76, confirmed=9, fixtures=17, refusals=47, stops=41)
assert control['review_before_fix'] == dict(direct='unknown', reported='accepted as durable')
assert control['before_fix'] == dict(outer_retirement='deployment writer busy',
                                     legacy_pending='promoted before v2 check')
assert set(control['groups']) == {
    'idle and running intent, stable registration, idempotent stop',
    'retained core grants and outer charges prevent false completion',
    'interrupted stop recovered exactly once, status is read only',
    'absent v2 fence cannot promote a pending write',
    'invalid selection, unexpected arguments, busy locks and changed evidence',
    'live original outer server and stop handler between roots',
    'direct v2 stop without outer initialization, partial history refused',
    'live compatibility Guardian, CPU model and gateway, outer initialized False',
    'live compatibility Guardian, CPU model and gateway, outer initialized True',
    'cached online stop report cannot prove a durable stop',
    'original outer owner with a live Guardian, charge preserved and tree drained',
    'malformed status and lost stop replies on both sides of durable commit'}
print('PASS managed C++ client, isolated stop and read-only installed status')
