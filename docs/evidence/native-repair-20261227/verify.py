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
initial = read('initial.json')
assert initial['build'] == 'capacity_translation_unit_collision'
assert set(initial['failures']) == set('abg') and set(initial['prior']) == set('cdefhij')
for failure in initial['failures'].values():
    check_lease(failure, False)
    assert failure['model_starts'] == 0
for row in initial['prior'].values():
    check_lease(row, True)
    check_build(row)
check_business(initial['prior']['d'], ['gateway', 'gateway'], True)
business, contract, capacity, device = [
    read(name + '.json') for name in ('business', 'contract', 'capacity', 'device')]
check_business(business, ['gateway', 'gateway'], True)
for row in (contract, capacity, device):
    check_lease(row, True)
    assert row['programs'] == business['programs'] and row['direct'] == business['direct']
    assert row['result']['model_starts'] == 0
for row in (contract, capacity):
    assert row['postflight'] == dict(stopped=True, starts=0, clean=True)
for row in (business, contract):
    test = row['result']
    assert test['publications'] == [4, 6, 8]
    assert all(test[key] for key in ('legacy_inputs_match', 'history_preserved',
                                     'protected_unchanged'))
    assert 'reissue retained root' in test['refusals']
test = contract['result']
assert test['cuts'] == [
    ['version-selection.json', 'before'], ['native-version-bootstrap.json', 'before'],
    ['native-deployment.pending', 'after'], ['policy.json', 'before'],
    ['A.json', 'after'], ['service.json', 'after']]
assert set(test['refusals']) == {
    'wrong receipt', 'wrong publication', 'another bootstrap', 'incomplete bootstrap',
    'replace prepared issuer', 'wrong cycle', 'stale revision', 'bad repair receipt',
    'substituted receipt path', 'deployment pending', 'different transaction',
    'changed retry', 'reissue retained root'}
full = dict(intents=128, generations=32, registrations=18, version_revision=327,
            desired='STOPPED', pools=['generations','service-publication-intents',
                                      'version-registrations'])
test = capacity['result']
assert test['before'] == dict(full, revision=2)
assert test['archived'] == dict(full, intents=127, generations=31, registrations=17,
                                revision=2, pools=[])
assert test['publication'] == 4 and test['version_revision'] == 328 and test['cuts'] == 2
assert all(test[k] for k in ('restored', 'stale_refused', 'reversed_retry_refused',
                             'busy_refused', 'pending_unchanged', 'active_reference_refused',
                             'protected'))
assert device['result'] == dict(full, revision=796, unchanged=472, model_starts=0)
prior = read('../native-managed-version-20261227/review.json')
for key in ('installation', 'versions'):
    assert device[key] == prior[key]
assert device['installation']['result']['state'] == 'STOPPED'
assert device['versions']['revision'] == 327 and not device['versions']['fallback_consumed']
mounts, replay = read('mounts.json'), read('replay.json')
for row in (mounts['capacity'], mounts['device'], replay):
    check_lease(row, True)
    check_build(row)
    assert row['direct'] == business['direct']
assert mounts['checks'] == replay['checks'] == 42
assert mounts['capacity']['programs'] == mounts['device']['programs']
assert mounts['capacity']['result'] == dict(capacity['result'], mount_refused_before_writes=True)
assert mounts['device']['result'] == device['result']
assert replay['result'] == dict(model_starts=0, staged_debit=True, automatic_profile=True,
    interrupted=True, refusals=5, exact_heads=True, prior_switch_preserved=True,
    repair_revision=2, protected=True)
assert mounts['capacity']['postflight'] == replay['postflight'] == contract['postflight']
assert replay['installation'] == device['installation'] and replay['versions'] == device['versions']
print('PASS native repair, interrupted deployment, retirement, takeover and stopped device')
