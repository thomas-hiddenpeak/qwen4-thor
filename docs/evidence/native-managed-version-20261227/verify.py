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


prior = read('../native-managed-publication-20261227/review.json')
pins = read('../native-profiles-20261224/bindings.json')
cpu, faults, device = [read(f + '.json') for f in ('cpu', 'faults', 'device')]
assert cpu['deployment'] == dict(comparisons=19, fixtures=14, rejections=87, starts=2)
assert cpu['selection'] == [516, 205] and cpu['inventory'] == 42
assert cpu['entry'] == dict(parsed=12, refused=8)
proof = cpu['proof']
assert proof['root_manifest_sha256'] == pins['primary']['manifest_sha256']
assert proof['compatibility_sha256'] == '28d20799ca6566daa938e3370d614bfd9170aaa10b0d2b0689001b015103e2dc'
assert proof['qualification_sha256'] == 'd83b1935a69c7f292dfaf758deed10f19c4eda700a159d8a592572dbaa479a14'
for name in ('primary', 'fallback'):
    assert proof['payloads'][name]['manifest_sha256'] == pins[name]['manifest_sha256']
    assert re.fullmatch('[0-9a-f]{64}', proof['payloads'][name]['binding_sha256'])
for row in (faults, device):
    check_lease(row, True)
    assert row['programs'] == device['programs']
    assert row['programs'].keys() == prior['programs'].keys()
    assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in row['programs'].values())
    assert row['result']['journal_released']
assert device['installation'] == prior['installation'] and device['direct'] == prior['direct']
assert device['installation']['revision'] == 796 and device['installation']['files'] == 42
assert device['installation']['result']['state'] == 'STOPPED'
assert device['versions'] == dict(
    revision=327, selected='primary', launch_payload='primary', pending=False,
    fallback_consumed=False, protected=False, model_actions=False,
    role_launch_authority=False, format='q4t-managed-versions-v1', registrations=18,
    unchanged=25, rejections=3, reference=True)
business = device['result']
assert business['inspections'] == ['primary', 'stopped'] and not business['rejected']
assert business['outcome'] == dict(chat=dict(http=200, text='42', finish='stop', tokens=87),
                                   revoked=401, charged=1, sealed=True, stopped=True)
f = faults['result']
assert f['inspections'] == ['primary', 'pending', 'confirmed', 'exhausted',
                            'resumed exhausted', 'checkpoint']
assert f['outcome'] == dict(model_starts=0, stopped=True, repair_available=True)
assert len(set(f['rejected'])) == len(f['rejected']) == 39
assert {'missing cycle pin', 'different cycle', 'pending startup', 'confirmed startup',
        'exhausted startup', 'exhausted after resume', 'running resume',
        'missing checkpoint startup', 'lost switch', 'different fallback decision',
        'terminal refund', 'full refund', 'foreign checkpoint', 'wrong permit',
        'duplicate pool', 'busy journal startup', 'pending head startup',
        'partial registration startup'} <= set(f['rejected'])
print('PASS native version admission, registered pair, protected recovery and managed Chat')
review = read('review.json')
check_lease(review, True)
check_lease(review['failed_harness'], False)
assert review['failed_harness']['reason'] == 'incorrect_snapshot_index'
assert review['failed_harness']['stopped'] and not review['failed_harness']['model_starts']
for name, original in [('before', True), ('after', False)]:
    test = review[name]
    check_lease(test, True)
    rc = 75 if original else 1
    assert test['result'] == dict(original=original, model_starts=0, charges=0,
        other_registry=rc, cross_registry_pending=rc, bad_pending_receipt=rc,
        same_registry_pending=75, withheld_decision=76 if original else 1, stopped=True)
assert review['direct'] == device['direct'] and review['installation'] == device['installation']
assert review['versions'] == device['versions'] and review['checks'] == f
assert review['programs'].keys() == device['programs'].keys()
assert review['programs']['q4t-guardian'] != device['programs']['q4t-guardian']
assert all(re.fullmatch('[0-9a-f]{64}', pin) for pin in review['programs'].values())
assert review['business'] == dict(business, mode='staged',
    outcome=dict(business['outcome'], profile_replayed_once=True))
print('PASS profile and retained decision guards, profile replay and authenticated Chat')
