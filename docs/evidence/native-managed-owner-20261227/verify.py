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


device = read('device.json')
prior = read('../native-managed-guard-20261226/device.json')
for key in ('revision', 'files', 'unchanged', 'result', 'operation', 'access', 'cases', 'arch', 'model'):
    assert device[key] == prior[key]
assert device['revision'] == 796 and device['result']['state'] == 'STOPPED'
assert device['files'] == 42 and device['unchanged'] and not device['registration_changed']
assert device['production_roles'] and device['synthetic_publication']
assert set(device['direct']) == {'guardian', 'entry', 'resource', 'ingress', 'engine'}
for version in ('programs', 'prior_programs'):
    assert len(device[version]) == 6
    assert all(re.fullmatch('[0-9a-f]{64}', v) for v in device[version].values())
failed = device['failed_runs']
assert {k: v['reason'] for k, v in failed.items()} == dict(
    a='bind_without_listen', b='startup_memory_insufficient', d='children_not_available',
    e='non_dumpable_worker', f='reader_not_captured')
assert failed['b']['deficits'] == [146403636, 120361268]
for row in failed.values():
    assert row['stopped']
    check_lease(row['lease'], False)
cpu = read('cpu.json')
assert cpu['selection'] == [516, 205]
assert cpu['custody'] == dict(comparisons=66, fixtures=20, rejections=46, starts=17)
assert len(set(cpu['guard'])) == 29
assert {'live-unknown', 'live-busy', 'live-hang', 'live-fault', 'probe-permit'} <= set(cpu['guard'])
assert cpu['exit'] == [dict(exit=c, pressure=c == 75, unknown=int(c != 75),
                            cleanup=True, business_ready=False) for c in (75, 1, 0)]
owner = read('owner.json')
live = read('monitor.json')
check_lease(owner['lease'], True)
check_lease(live, True)
assert owner['negative']['rejects'] == ['lease_binding', 'duplicate', 'root', 'controller']
assert owner['control']['rejects'] == ['core_revision', 'outer_revision',
                                      'occupied_backend', 'second_owner']
assert owner['control']['checks'] == ['root_loss_stop_before_retry']
assert owner['control']['generations']['model'] == 0
for mode, row in [('control', owner['control']), ('business', owner['business']),
                  ('monitor', live['monitor'])]:
    assert row['mode'] == mode
    assert row['approved'] == 'a067ba62d03157c2649dfba91b924dbe25cf7481c45100da048cea62fd7597e2'
    assert row['charged'] == (2 if mode == 'business' else 1)
    assert row['stopped'] and row['locks_released'] == 4
    if mode == 'control':
        continue
    assert row['usage_sealed'] and row['selected'] in ('light', 'primary')
    assert row['generations']['model'] == row['generations']['controller'] == 2
    assert row['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)] * 3
    generations = [v for v in row['checks'] if isinstance(v, dict)]
    assert [g['generation'] for g in generations if g['model_verified']] == [1, 2]
assert 'gateway_replaced_model_preserved' in owner['business']['checks']
assert 'reader_timeout_and_recovery_same_model' in live['monitor']['checks']
assert 'controller_replaced_guardian_preserved' in live['monitor']['checks']
review = read('review.json')
check_lease(review, True)
assert review['direct'] == device['direct']
assert set(review['programs']) == set(device['programs'])
assert all(re.fullmatch('[0-9a-f]{64}', v) for v in review['programs'].values())
assert review['programs']['q4t-guardian'] != device['programs']['q4t-guardian']
assert all(device[k] == v for k, v in review['installation'].items())
assert review['installation']['result']['state'] == 'STOPPED'
assert review['custody'] == dict(comparisons=69, fixtures=20, rejections=48, starts=17)
assert set(review['guard']) == set(cpu['guard']) | {'live-close'}
for mode, count in review['guard'].items():
    assert count == int(mode in {'fault', 'after', 'live-close', 'live-fault', 'late-fault',
                                 'probe-change'})
assert review['exit'] == cpu['exit'] + [
    dict(fault=mode, blocked_before_ready=True, probe_required=mode == 'cuda',
         cleanup=True, business_ready=False) for mode in ('ple', 'cuda')]
for mode in ('control', 'business'):
    assert review[mode] == owner[mode]
print('PASS supervised recovery, early faults, retained stop and custody, nine Chat responses')
