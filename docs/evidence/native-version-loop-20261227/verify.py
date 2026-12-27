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


def check_build(row):
    assert set(row['programs']) == {'q4t', 'q4t-guardian', 'q4t-ingress',
        'q4t-cuda-probe', 'q4t-resource-enter', 'q4t-resource-control'}
    for digest in row['programs'].values():
        assert re.fullmatch('[0-9a-f]{64}', digest)


def check_business(row, roles, sealed):
    check_lease(row, True)
    check_build(row)
    assert row['direct'] == ['entry', 'resource', 'guardian', 'ingress', 'engine']
    result = row['result']
    assert result['model_starts'] == 2 and result['revoked'] == 401
    assert result['roles'] == roles and result['inherited'] == result['sealed'] == sealed
    assert all(result[k] for k in ['observer_replaced', 'retired', 'terminal', 'stopped'])
    expected = dict(model=2, gateway=2, controller=2)
    assert result['generations'] == expected
    assert result['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)] * 2
    stages = result['stages']
    assert all(not (s[4] and (s[6] or s[7])) for s in stages)
    assert any(s[4] and s[5] == 'primary' and not s[9] for s in stages)
    assert any(s[6] and s[5] == 'primary' and s[8] == 1 for s in stages)
    assert any(s[4] and s[5] == 'fallback' and s[1:4] == [2]*3 for s in stages)
    assert stages[-1] == ['QUARANTINED', 2, 2, 2, False, 'fallback', False, True, 2, True]
    assert row['postflight'] == dict(stopped=True, starts=2, clean=True,
        usage='sealed' if sealed else 'active', inherited=sealed, terminal=True,
        role=roles[1], first=roles[0], completed=expected)


cpu, initial, gateway, transfer, device = [
    read(name + '.json') for name in ('cpu', 'initial', 'gateway', 'transfer', 'device')]
assert cpu['deployment'] == dict(comparisons=19, fixtures=14, rejections=87, starts=2)
assert cpu['selection'] == [516, 205] and cpu['inventory'] == 42
assert cpu['versions'] == dict(matches=26, rejections=55, interrupted=3)
source = (Path(__file__).resolve().parents[3]/'src/service/native_managed_version.cpp').read_text()
assert len(cpu['qualified_pairs']) == 2
for key in ('root_manifest_sha256', 'compatibility_sha256', 'qualification_sha256'):
    pins = {entry[key] for entry in cpu['qualified_pairs']}
    assert len(pins) == 2 and all(pin in source for pin in pins)
for failure in initial.values():
    check_lease(failure, False)
    assert failure['result']['stopped'] and failure['result']['clean']
assert initial['fixture']['result']['starts'] == 0
assert initial['handoff']['result']['usage'] == 'active'
assert initial['handoff']['result']['terminal']
check_business(gateway, ['gateway', 'gateway'], True)
check_business(device, ['model', 'controller'], False)
installed = read('../native-managed-version-20261227/review.json')
for key in ('installation', 'versions'):
    assert device[key] == installed[key]
assert device['installation']['result']['state'] == 'STOPPED'
assert device['versions']['revision'] == 327 and not device['versions']['fallback_consumed']
check_lease(transfer, True)
assert transfer['programs'] == gateway['programs']
result = transfer['result']
assert result['model_starts'] == 0 and len(result['cuts']) == 9
assert set(result['rejections']) == {'missing target pin', 'unknown target', 'wrong predecessor',
                                     'different request', 'foreign journal stage', 'lost checkpoint'}
assert result['transfers'] == [
    dict(revision=n, pending=n == 6, terminal=n != 6, spent=True) for n in (4, 6, 8)]
checks = transfer['checks']
assert len(checks['inspections']) == 6 and len(checks['rejected']) == 39
assert {'terminal refund', 'full refund', 'wrong pending cycle',
        'wrong confirmed cycle', 'pending head startup'} <= set(checks['rejected'])
assert checks['journal_released'] and checks['outcome']['stopped']
print('PASS version decisions, retired payloads, verified takeover and preserved checkpoints')

review = read('review.json')
check_business(review, ['model', 'controller'], False)
assert review['runtime_programs'] == device['programs']
assert review['programs']['q4t'] != device['programs']['q4t']
for key in ('installation', 'versions'):
    assert review[key] == device[key]
assert review['inventory'] == 42
proof = review['result']
assert proof['old_refused'] and proof['untouched_usage'] and proof['terminal_restored']
assert proof['rejected_generation_delta'] == [1, 0] and proof['revisions'] == [4, 6]
check_lease(review['guards'], True)
assert review['guards']['result'] == dict(model_starts=0, unchanged_slots=True,
    rejections=['running', 'no_matching_fault', 'live_owner', 'wrong_generation'])
print('PASS stopped publication and rollback after unsealed version failures')

early = read('early.json')
check_lease(early, True)
check_build(early)
assert early['inventory'] == 42
assert early['programs']['q4t'] != review['programs']['q4t']
for key in ('installation', 'versions'):
    assert early[key] == review[key]
assert early['result'] == dict(model_starts=0, prior_refused=True,
    mismatched_generation_refused=True, terminal_restored=True, usage_generation=1,
    unchanged_usage=True, generations=dict(model=1, controller=1, gateway=2),
    revisions=[4, 6])
print('PASS retained primary usage when the fallback gateway fails before the next model grant')

loading = read('loading.json')
check_lease(loading, True)
check_build(loading)
assert loading['inventory'] == 42 and loading['programs']['q4t'] != early['programs']['q4t']
for key in ('installation', 'versions'):
    assert loading[key] == early[key]
assert set(loading['variants']) == {'loading', 'controllers'}
for case, primary in [('loading', 'model'), ('controllers', 'controller')]:
    assert loading['variants'][case] == dict(
        early['result'], roles=[primary, 'controller'], usage='active',
        confirmed=False, stopped=True, grants_retired=True,
        generations=dict(model=2, controller=2, gateway=2),
        rejections=['mismatched_generation', 'missing_terminal', 'already_confirmed'])
print('PASS usage before replacement Begin, including repeated controller faults')
attempt = loading['fixture']
check_lease(attempt, False)
assert attempt['reason'] == 'fixture_logical_clock_cooldown' and attempt['model_starts'] == 0
assert attempt['retired'] and 0 < attempt['retry_after_ns'] <= 5_000_000_000
