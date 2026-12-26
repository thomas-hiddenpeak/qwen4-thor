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
assert cpu['parser'] == 663 and cpu['synthetic_clock'] and not cpu['real_device_hang']
assert cpu['inputs'] == ['valid'] and cpu['stable'] == ['refused', 'refused', 'accepted']
assert cpu['exits'] == read('../native-managed-owner-20261227/review.json')['exit']
s = cpu['session']
assert s['generation'] == 1 and s['fault'] == 'EXECUTION_DEADLINE' and s['confirmed_seconds'] == 2
for field in ('verified_model', 'no_libpython_observed', 'stale_degraded', 'file_wait_healthy',
              'same_roles', 'probe_required', 'usage_sealed', 'stopped'):
    assert s[field] is True
assert s['degraded_chat'] == s['recovered_chat'] == dict(http=200, text='42', finish='stop', tokens=5)
prior = read('../native-managed-resume-20261227/stop.json')
device = read('device.json')
check_lease(device, True)
assert device['direct'] == prior['direct']
assert set(device['programs']) == set(prior['programs'])
assert all(re.fullmatch('[0-9a-f]{64}', sha) for sha in device['programs'].values())
assert device['installation'] == prior['installation']
assert device['installation']['revision'] == 796 and device['installation']['files'] == 42
assert device['installation']['result']['state'] == 'STOPPED'
model = device['progress']
assert model['approved'] == prior['stop']['approved'] and model['mode'] == 'progress'
assert model['checks'] == [dict(generation=1, model_verified=True, gateway=1, controller=1),
                           'fresh_progress_after_chat_same_generation']
assert model['generations'] == dict(controller=1, gateway=1, model=1)
assert model['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)]
assert model['charged'] == 1 and model['stopped'] and model['locks_released'] == 4
assert model['usage_sealed'] and model['selected'] in ('light', 'primary')
print('PASS managed progress identity, deadline, stable evidence and isolated Chat')

review = read('review.json')
check_lease(review, True)
assert review['repeated'] == ['parser', 'session', 'exits']
for key in ('direct', 'installation', 'progress'):
    assert review[key] == device[key]
assert review['programs'].keys() == device['programs'].keys()
assert all(re.fullmatch('[0-9a-f]{64}', value) for value in review['programs'].values())
changed = {name for name, pin in review['programs'].items() if device['programs'][name] != pin}
assert changed == {'q4t', 'q4t-guardian', 'q4t-resource-enter'}
wall = read('stability.json')
assert set(wall) == {'success', 'unavailable', 'timeout'}
for mode, row in wall.items():
    failed = mode != 'success'
    assert row['elapsed_s'] >= (605 if mode == 'timeout' else 600)
    assert row['state'] == ('READY_DEGRADED' if failed else 'READY')
    assert row['frozen'] is failed and row['writes'] == int(not failed)
    assert row['same_roles'] and row['usage_sealed'] and row['budgets_preserved']
    assert row['chats'] == [s['degraded_chat']] * 2
print('PASS three wall-clock stability paths and reviewed production build')
