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


cpu = read('cpu.json')
assert cpu['deployment'] == dict(comparisons=19, fixtures=14, rejections=87, starts=2)
assert cpu['selection'] == [516, 205] and cpu['inventory'] == 42
assert cpu['versions'] == dict(matches=26, rejections=55, interrupted=3)
source = (Path(__file__).resolve().parents[3]/'src/service/native_managed_version.cpp').read_text()
assert len(cpu['qualified_pairs']) == 2
for key in ('root_manifest_sha256', 'compatibility_sha256', 'qualification_sha256'):
    pins = {entry[key] for entry in cpu['qualified_pairs']}
    assert len(pins) == 2 and all(pin in source for pin in pins)
generation, changes, timing, business = [
    read(name + '.json') for name in ('generation', 'changes', 'timing', 'business')]
check_business(business, ['gateway', 'gateway'], True)
assert business['result']['publications'] == [4, 6, 8]
assert all(business['result'][k] for k in (
    'legacy_inputs_match', 'history_preserved', 'protected_unchanged'))
prior = read('../native-managed-version-20261227/review.json')
for key in ('installation', 'versions'):
    assert business[key] == prior[key]
assert business['installation']['result']['state'] == 'STOPPED'
assert business['versions']['revision'] == 327 and not business['versions']['fallback_consumed']
check_lease(timing, False)
assert timing['failure'] == 'pending takeover at 142 s'
assert timing['clean'] and timing['primary_chat']
assert timing['generations'] == business['result']['generations']
assert timing['programs'] == business['programs'] == generation['programs']
assert timing['first']['idle_samples'][2] == [True, 112]
for test in (timing['first'], timing['retry']):
    assert len(test['spare_bytes']) == 2 and min(test['spare_bytes']) >= 0
check_lease(changes, True)
assert changes['result'] == dict(directions=2, denied=27)
assert re.fullmatch('[0-9a-f]{64}', changes['adapter'])
for row in (generation['initial'], generation):
    check_lease(row, True)
    check_build(row)
    assert row['direct'] == business['direct']
    result = row['result']
    assert result['swapped'] and result['changed_origin']
    assert result['unchanged'] == 472 and result['model_starts'] == 0
    assert result['denied'] == ['rehashed abort', 'same program', 'primary manifest',
        'backup manifest', 'primary origin', 'backup origin', 'wrong model',
        'write option', 'duplicate']
    q = result['qualification']
    assert q['format'] == 'q4t-native-release-qualification-v1'
    import hashlib
    digest = hashlib.sha256(json.dumps(q, sort_keys=True, separators=(',', ':')).encode())
    assert digest.hexdigest() == result['pair_sha256']
    for key, approval in zip(('forward', 'reverse'), cpu['qualified_pairs']):
        assert {k: q[key][k] for k in approval} == approval
        assert q[key]['root_manifest_sha256'] == q[key]['payloads']['primary']['manifest_sha256']
    for a, b in [('primary', 'fallback'), ('fallback', 'primary')]:
        assert q['forward']['payloads'][a] == q['reverse']['payloads'][b]
print('PASS native qualification, independent approvals, takeover, stopped device')
