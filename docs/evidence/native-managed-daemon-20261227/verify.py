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


prior = read('../native-managed-dispatch-20261227/review.json')
first, final = read('initial.json'), read('device.json')
assert first['entry_cases'] == 7 and first['wait_ms'] == 50 and final['wait_ms'] == 1
for row in (first, final):
    check_lease(row, True)
    assert row['installation'] == prior['installation'] and row['direct'] == prior['direct']
    assert row['installation']['revision'] == 796 and row['installation']['files'] == 42
    assert row['installation']['result']['state'] == 'STOPPED'
    assert row['programs'].keys() == prior['programs'].keys()
    assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in row['programs'].values())
    approved = prior['recovery']['approved']
    assert row['negative'] == dict(approved=approved, mode='negative', rejections=10, unchanged=True)
    for key in ('timeout', 'bound'):
        r = row[key]
        bound = key == 'bound'
        assert r['mode'] == key and r['approved'] == approved
        assert r['receipt'] == ('READY' if bound else 'UNKNOWN')
        assert r['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)]
        assert r['daemon_session'] and r['stdio_null'] and r['ready_after_return']
        assert r['binding_checked'] is bound and r.get('removed', False) is bound
        assert r['charged'] == 1 and r['locks_released'] == 4
        assert r['stopped'] and r['reaped'] and r['port_closed'] and r['usage_sealed']
assert final['programs']['q4t-guardian'] != first['programs']['q4t-guardian']
assert final['timeout']['runtime_held_at_timeout']
assert final['lost'] == dict(approved=approved, mode='lost', model_starts=0, same_roles=True,
                             stopped=True, charged=1, reaped=True)
print('PASS independent managed owner, client loss, startup timeout, resource entry and Chat')

review = read('review.json')
check_lease(review, True)
for key in ('direct', 'installation', 'negative', 'lost', 'bound'):
    assert review[key] == final[key]
assert review['programs'].keys() == final['programs'].keys()
assert review['programs']['q4t-guardian'] != final['programs']['q4t-guardian']
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in review['programs'].values())
assert set(review['fixtures']) == {'18', '19'}
assert len(set(review['fixtures'].values())) == 2
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in review['fixtures'].values())
assert review['signals'] == dict(
    before=[dict(window=w, unchanged=False, desired='STOPPED', child_exit=0)
            for w in ['fork', 'session']],
    after=[dict(window=w, unchanged=True, desired='RUNNING', child_exit=1)
           for w in ['fork', 'session', 'owner']])
print('PASS reproduced stale stop, isolated signals and reviewed bound startup')
