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


prior = read('../native-managed-daemon-20261227/review.json')
pins = read('../native-profiles-20261224/bindings.json')
cpu, chat, device = [read(f + '.json') for f in ('cpu', 'business', 'device')]
assert cpu['deployment'] == dict(comparisons=19, fixtures=14, rejections=87, starts=2)
assert cpu['selection'] == [516, 205] and cpu['inventory'] == 42
assert set(cpu['qualified']) == {'retained-primary', 'retained-fallback',
                                 'primary-fallback', 'fallback-primary'}
assert cpu['refused'] == ['primary-retained', 'fallback-retained']
for pair, row in cpu['qualified'].items():
    version = 'v7' if pair.startswith('retained') else 'v1'
    assert row['kind'] == 'q4t-profile-migration-permit-' + version
    assert re.fullmatch('[a-f0-9]{64}', row['sha256'])
for row in (chat, device):
    check_lease(row, True)
    assert row['installation'] == prior['installation'] and row['direct'] == prior['direct']
    assert row['installation']['revision'] == 796 and row['installation']['files'] == 42
    assert row['installation']['result']['state'] == 'STOPPED'
    assert row['programs'].keys() == prior['programs'].keys()
    assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in row['programs'].values())
assert device['original'] == dict(deployment_ready=True, publication_revision=6,
                                  manifest_sha256=pins['primary']['manifest_sha256'], rollback=True)
for row in (chat['result'], device['interrupt']):
    assert row['revisions'] == [0, 2, 4, 6] and row['preserved'] == 6
    assert row['leases_released'] == 5 and row['stopped'] and row['rollback']
assert chat['result']['model_starts'] == 1 and chat['result']['service'] == dict(
    chat=dict(http=200, text='42', finish='stop', tokens=87), revoked=401,
    charged=1, sealed=True, stopped=True)
v = device['interrupt']
assert not v['model_starts'] and len(v['cuts']) == 17 and len(set(v['rejected'])) == 24
assert {'foreign pending', 'version cycle', 'wrong rollback target', 'failed decision',
        'checkpoint reserve', 'running intent', 'changed init', 'published journal missing',
        'competing publication', 'spent request'} <= set(v['rejected'])
assert {'ledger.json', 'current', 'policy.json', 'service.json', 'q4t'} <= {
    name for name, when, n in v['cuts'] if when == 'before' and n == 1}
assert device['retained'] == dict(mode='retained', history_bound=True, protected=True,
    cuts=[], revisions=[0, 2, 4, 4], model_starts=0, rejected=['unqualified reverse migration'])
review = read('review.json')
before = review['baseline']
for entry in (before, review):
    check_lease(entry, True)
    assert entry['programs'].keys() == prior['programs'].keys()
    assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in entry['programs'].values())
assert before['programs'] == device['programs'] != review['programs']
assert review['installation'] == prior['installation'] and review['direct'] == prior['direct']
assert review['interrupt'] == v and review['retained'] == device['retained']
for result, fixed in [(before['result'], False), (review['review'], True)]:
    assert result == dict(original=not fixed, model_starts=0, no_partial_switch=fixed,
                          no_reseed=fixed, launcher_required=fixed, replay_after_progress=fixed)
print('PASS native stopped publication, migration, interruption recovery and review regressions')
