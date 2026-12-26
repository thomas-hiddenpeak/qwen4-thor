"""Verify the stage receipts without touching a service or a GPU."""
from pathlib import Path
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


cpu = read('cpu.json')
prior = read('../native-managed-resume-20261227/cpu.json')
for key in ('offline', 'cuts', 'custody'):
    assert cpu[key] == prior[key]
assert cpu['entry_cases'] == 7 and cpu['initial_failure'] == 'fixture_reopened_held_writer_lock'
rows = {row['mode']: row for row in cpu['reclaim']}
assert len(rows) == len(cpu['reclaim']) == 14
for mode in ('mismatch', 'live', 'stale', 'replaced', 'live-guardian',
             'live-model', 'live-controller', 'live-gateway'):
    assert rows[mode] == dict(mode=mode, rejected=True, unchanged=True)
assert rows['same']['denied'] == [
    'outer-runtime.lock', 'guardian.lock', 'deployment.lock', 'writer.lock',
    'outer-recovery/writer.lock', 'without_domain', 'wrong_pin', 'duplicate', 'core',
    'outer', 'populated_survived']
for mode, count in [('same', 3), ('same-empty', 0), ('same-stop', 3),
                    ('running', 3), ('quarantine', 3), ('partial', 2)]:
    row = rows[mode]
    assert row['retired'] == count and row['previous_boot'] == (not mode.startswith('same'))
    assert row['desired'] == ('RUNNING' if mode in ('same', 'same-empty', 'running') else 'STOPPED')
    assert row['repeated_without_writes'] and not row['device_authorized'] and not row['model_actions']

prior = read('../native-managed-domain-20261227/review.json')
device = read('device.json')
check_lease(device, True)
assert device['installation'] == prior['installation'] and device['direct'] == prior['direct']
assert device['installation']['revision'] == 796 and device['installation']['files'] == 42
assert device['installation']['result']['state'] == 'STOPPED'
assert device['programs'].keys() == prior['programs'].keys()
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in device['programs'].values())
model = device['domain']
assert model['mode'] == 'recover' and model['approved'] == prior['domain']['approved']
assert model['rejected'] == ['wrong_digest', 'missing_binding', 'stopped_resume', 'outside_outer']
assert model['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)]
assert model['cooldown'] and model['cooldown_ns'] >= 30_000_000_000
assert model['same_roles'] == ['controller', 'gateway', 'guardian', 'journal', 'model', 'outer_owner']
assert model['last'] == ['READY', 1, 'none']
assert model['binding_recorded'] and model['privileges_dropped'] and model['service_retained']
assert model['charged'] == 2 and model['locks_released'] == 4
assert model['stopped'] and model['port_closed'] and model['removed'] and model['usage_sealed']
print('PASS empty-domain retirement, conflicting evidence, charged resume and real Chat')
