"""Offline validation of protected CPU admission observations on Thor."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = 'tools/serve_recovery/host_entry.py'
OLD = 'c0531200237ead1ad4e908959bd87ecdaa8161a66cd27997ce181f36ba6ec564'
NEW = hashlib.sha256((ROOT/SOURCE).read_bytes()).hexdigest()
assert NEW != OLD
plan = HERE.parent/'serve-inference-contract-release-20261214/registration/distribution-plan.json'
roles = json.loads(plan.read_bytes())['roles']
assert set(roles) == {'primary', 'fallback'}
assert all(row['files']['source/'+SOURCE] == OLD for row in roles.values())


def read(name, digest):
    row = json.loads((HERE/(name+'.json')).read_bytes())
    assert row.get('arch', row.get('host')) == 'aarch64' and 'Thor' in row['model']
    assert row['source'] == digest and row['clean'] and not row['runtime_created']
    return row


def no_roles(row):
    assert row['total'] == 0
    assert row['active'] == dict(model=None, controller=None, gateway=None)


for label, digest in (('before', OLD), ('after', NEW)):
    probe = read(label, digest)
    no_roles(probe)
    assert probe['core'] == 'RUNNING' and probe['enabled'] is False
    for action in ('occupied', 'writer', 'disable', 'clear'):
        case = probe[action]
        assert case['initial'] == probe['clear']['initial'] and case['initial']['outer_enabled']
        result = case['result']
        if action == 'writer' and label == 'after':
            assert result == dict(error='BlockingIOError', errno=11)
            continue
        assert result['model_actions'] is False
        assert result['service_id'] == case['initial']['service_id']
        reason = ('entry_already_owned' if action in ('occupied', 'writer') else
                  'outer_disabled' if action == 'disable' and label == 'after' else 'entry_absent')
        assert result['reason'] == reason
        assert result['entry_owned'] == (reason == 'entry_already_owned')
        assert result['resume_needed'] == (reason == 'entry_absent')
        assert result['outer_enabled'] == (reason != 'outer_disabled')

    events = read(label+'-interleave', digest)
    if label == 'before':
        events['rearm'] = read('before-rearm', digest)['rearm']
    for action, reason in [('occupied', 'entry_already_owned'), ('disable', 'outer_disabled'),
                           ('stop', 'operator_stopped'), ('rearm', 'outer_changed'), ('clear', None)]:
        row = events[action]
        no_roles(row)
        checkpoint = row['checkpoint']
        assert checkpoint['invocation'] is None
        assert checkpoint['bootstrap'] == dict(selected=False, model_actions=False)
        assert row['preserved'] and row['outer'] == (action != 'disable')
        assert row['desired'] == ('STOPPED' if action == 'stop' else 'RUNNING')
        if action == 'rearm':
            assert row['revision'] == 3
        if label == 'before' or not reason:
            assert row['result'] == dict(status='TEST_RESOURCE_ENTRY', pid=checkpoint['pid'])
        else:
            result = row['result']
            assert result['status'] == 'NO_ACTION' and result['reason'] == reason
            assert result['model_actions'] is False
            assert not result.get('resume_needed')
            assert bool(result.get('entry_owned')) == (action == 'occupied')

selected = (HERE/'selected.txt').read_text().splitlines()
log = (HERE/'host-tests.log').read_text()
assert len(set(selected)) == 12 and 'Ran 12 tests in ' in log and log.rstrip().endswith('OK')
for name in selected:
    assert '('+name+') ... ok' in log
    if 'test_host_trigger_admission' in name:
        events = json.loads((HERE/(name.split('.')[-1]+'.json')).read_bytes())
        first, action, end = events
        assert first['model_gpu_starts'] == 0
        assert action['native'] and action['before'] == action['after']
        assert end == dict(event='cleaned', resources_removed=True, owned_units_absent=True,
                           existing_host_services_changed=False)
print('PASS four probe cases, five bootstrap cases, 12 Thor CPU integration tests')
