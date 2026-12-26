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
prior = read('../native-managed-reclaim-20261227/cpu.json')
for key in ('offline', 'cuts', 'reclaim'):
    assert cpu[key] == prior[key]
assert cpu['custody'] == dict(comparisons=95, fixtures=26, rejections=58, starts=17)
prior = read('../native-managed-reclaim-20261227/device.json')
device = read('device.json')
check_lease(device, True)
assert device['installation'] == prior['installation'] and device['direct'] == prior['direct']
assert device['installation']['revision'] == 796 and device['installation']['files'] == 42
assert device['installation']['result']['state'] == 'STOPPED'
assert device['programs'].keys() == prior['programs'].keys()
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in device['programs'].values())
model = device['recovery']
assert model['mode'] == 'retire-writer' and model['approved'] == prior['domain']['approved']
assert model['checks'] == ['protected_same_owner_same_ticket',
                           dict(generation=1, gateway=2, controller=2, model_verified=True)]
assert model['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)]
assert model['cooldown_ns'] >= 30_000_000_000 and model['selected'] == 'light'
assert model['generations'] == dict(controller=2, gateway=2, model=1)
assert model['charged'] == 2 and model['locks_released'] == 4
assert model['stopped'] and model['usage_sealed']
print('PASS custody, dispatch failures, writer contention, charged recovery and real Chat')

review = read('review.json')
check_lease(review, True)
assert review['custody'] == dict(comparisons=106, fixtures=33, rejections=68, starts=17)
for key in ('direct', 'installation'):
    assert review[key] == device[key]
assert review['programs'].keys() == device['programs'].keys()
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in review['programs'].values())
assert review['programs']['q4t-guardian'] != device['programs']['q4t-guardian']
assert review['recovery']['cooldown_ns'] >= 30_000_000_000
assert review['recovery'] == dict(model, cooldown_ns=review['recovery']['cooldown_ns'])
print('PASS withheld bootstrap, retained stop on rename failure and reviewed owner')
