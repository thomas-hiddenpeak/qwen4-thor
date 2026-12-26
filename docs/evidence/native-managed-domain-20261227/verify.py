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


run = read('run.json')
early = read('early.json')
resume = read('resume.json')
prior = read('../native-managed-progress-20261227/review.json')
for row in (run, early, resume):
    check_lease(row, row is not early)
assert run['direct'] == prior['direct']
assert set(run['programs']) == set(prior['programs'])
assert all(re.fullmatch('[0-9a-f]{64}', value) for value in run['programs'].values())
assert run['installation'] == prior['installation']
assert run['installation']['files'] == 42 and run['installation']['revision'] == 796
assert run['installation']['result']['state'] == 'STOPPED'
assert run['entry_cases'] == 7
assert run['custody'] == dict(comparisons=69, fixtures=20, rejections=48, starts=17)
control = run['control']
assert control['mode'] == 'control' and control['stopped'] and control['locks_released'] == 4
assert control['generations'] == dict(controller=1, gateway=1, model=0)
assert control['checks'] == ['root_loss_stop_before_retry']
assert control['rejects'] == ['core_revision', 'outer_revision', 'occupied_backend', 'second_owner']
assert early['failure'] == 'outer_readiness_assertion' and early['charged'] == 2
assert early['stopped'] and early['removed'] and early['retired']
assert early['generations'] == dict(controller=1, gateway=1, model=1)
for name, data in [('run', run['domain']), ('resume', resume['domain'])]:
    assert data['approved'] == control['approved'] == prior['progress']['approved']
    assert data['mode'] == name
    assert data['same_roles'] == ['controller', 'gateway', 'guardian', 'journal',
                                 'model', 'outer_owner']
    rejected = ['wrong_digest', 'missing_binding', 'stopped_resume', 'outside_outer']
    assert data['rejected'] == rejected + (['revoked'] if name == 'run' else [])
    for field in ('binding_recorded', 'privileges_dropped', 'stopped', 'removed',
                  'usage_sealed', 'port_closed', 'service_retained'):
        assert data[field] is True
    assert data['locks_released'] == 4 and data['charged'] == 1 + int(name == 'resume')
    assert data['chats'] == prior['progress']['chats'] * (2 if name == 'run' else 1)
    if name == 'run':
        assert data['last'] == ['READY_DEGRADED', 1, 'resource_observation_unavailable']
    else:
        assert data['last'][0:2] == ['READY', 1] and data['cooldown']
        assert data['cooldown_ns'] >= 30_000_000_000
print('PASS managed owner and service leaf, resume, revocation, Chat and cleanup')

review = read('review.json')
check_lease(review, True)
for field in ('domain', 'installation', 'direct'):
    assert review[field] == run[field]
assert review['programs'].keys() == run['programs'].keys()
assert all(re.fullmatch('[0-9a-f]{64}', value) for value in review['programs'].values())
pins = review['pin_denied_at_ns']
assert set(pins) == {'republished', 'revoked'}
assert all(0 < age < 2_000_000_000 for age in pins.values())
guards = {row['mode']: row for row in review['launch_guards']}
assert len(guards) == len(review['launch_guards']) == 30
assert all(row['locks_released'] == 5 and row['model_starts'] == 0 for row in guards.values())
assert guards['resource']['grants'] == guards['foreign']['grants'] == 0
assert guards['barrier']['grants'] == 1 and guards['barrier']['barrier_revoked']
print('PASS unchanged sample rejected after publication replacement and revocation')
