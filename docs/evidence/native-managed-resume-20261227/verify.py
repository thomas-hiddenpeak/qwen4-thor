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
assert cpu['control'] == dict(calls=78, confirmed=9, fixtures=18, refusals=47, stops=41)
assert cpu['custody'] == dict(comparisons=69, fixtures=20, rejections=48, starts=17)
assert cpu['initial_failure'] == 'read_only_status_unavailable_with_staged_outer_checkpoint'
assert cpu['cuts'] == [
    dict(core=c, outer=o, remaining=n, stopped=True, quarantined=True, preserved=True)
    for c, o, n in [(0, 1, 3), (1, 0, 2), (2, 0, 1), (3, 0, 0), (0, 2, 0)]]
rows = {r['mode']: r for r in cpu['offline']}
assert len(rows) == len(cpu['offline']) == 12
for mode in ('same', 'current', 'foreign', 'uncertain', 'resource', 'replaced'):
    assert rows[mode] == dict(mode=mode, rejected=True, unchanged=True)
for mode, count in [('idle', 0), ('empty', 0), ('running', 3), ('quarantine', 3),
                    ('partial', 2), ('advance', 2)]:
    row = rows[mode]
    assert row['retired'] == count and row['previous_boot'] == bool(count)
    assert row['desired'] == ('RUNNING' if mode in ('running', 'idle') else 'STOPPED')
    assert row['repeated_without_writes'] and not row['device_authorized'] and not row['model_actions']
prior = read('../native-managed-owner-20261227/review.json')
device, final = read('device.json'), read('final.json')
assert final['installation'] == prior['installation']
assert all(device[k] == v for k, v in final['installation'].items())
assert device['revision'] == 796 and device['files'] == 42 and device['unchanged']
assert device['result']['state'] == 'STOPPED' and not device['registration_changed']
assert device['simulated_previous_boot'] and device['production_roles'] and not device['actual_reboot']
for build in (device, final):
    check_lease(build, True)
    assert build['direct'] == prior['direct']
    assert set(build['programs']) == set(prior['programs'])
    assert all(re.fullmatch('[0-9a-f]{64}', sha) for sha in build['programs'].values())
assert device['programs']['q4t-guardian'] != final['programs']['q4t-guardian']
assert final['resume'] == device['resume']
for mode in ('cooldown', 'resume'):
    row = device[mode]
    assert row['mode'] == mode and row['approved'] == prior['business']['approved']
    assert row['rejects'] == ['stopped', 'stale_revisions', 'durable_stop']
    assert row['checks'][0] == 'original_cooldown_without_recharge'
    assert row['checks'][-1] == 'elapsed_cooldown'
    assert row['charged'] == 2 and row['stopped'] and row['locks_released'] == 4
    if mode == 'cooldown':
        assert not row['chats'] and row['generations'] == dict(controller=1, gateway=1, model=0)
    else:
        assert row['usage_sealed'] and row['selected'] in ('primary', 'light')
        assert row['generations'] == dict(controller=2, gateway=2, model=2)
        assert row['checks'][1] == dict(generation=2, model_verified=True, gateway=2, controller=2)
        assert row['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)]
stop = read('stop.json')
check_lease(stop, True)
assert stop['installation'] == final['installation'] and stop['direct'] == final['direct']
assert set(stop['programs']) == set(final['programs'])
assert all(re.fullmatch('[0-9a-f]{64}', sha) for sha in stop['programs'].values())
assert stop['programs']['q4t-guardian'] != final['programs']['q4t-guardian']
assert stop['stop'] == dict(approved=final['resume']['approved'], mode='stop-writer',
    rejects=['stopped', 'stale_revisions', 'durable_stop'], charged=1, stopped=True,
    checks=['original_cooldown_without_recharge', 'protected_until_stop_persisted'],
    chats=[], locks_released=4, generations=dict(controller=0, gateway=0, model=0))
print('PASS native resume, five interrupted renames, cooldown, two Chat and protected stop')
