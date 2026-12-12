"""Reconcile capacity observations, file-read counts and native checks with issued packages."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def verify():
    issued = read(HERE.parent / 'serve-chat-uploads-release-20261212/issued.json')['publication']
    historical = read(HERE.parent / 'serve-realtime-duplex-delivery-20261120/acceptance.json')
    before, after = [read(HERE / f'{name}.json') for name in ('before', 'after')]
    for key in ('current_manifest', 'historical_manifest', 'current_files', 'historical_files', 'historical_plan'):
        assert before[key] == after[key]
    assert after['current_manifest'] == issued['primary'] and historical['revision'] == 386
    assert after['historical_manifest'] == historical['current']['manifest_sha256']
    for key in ('current_files', 'historical_files'):
        assert set(after[key]) == {'primary', 'light'} and len(set(after[key].values())) == 2
    for r, n in ((before, 2), (after, 1)):
        caps = dict(primary=n, light=n)
        assert r['opens'] == dict(package=caps, migration=caps, managed_source=dict(caps, registry=n))
    assert set(after['modules']) == set(before['modules']) == {
        'tools.serve_recovery.'+n for n in ('profile_bundle', 'profile_manager', 'profile_record')}
    for name, digest in after['modules'].items():
        module = ROOT / (name.replace('.', '/')+'.py')
        assert hashlib.sha256(module.read_bytes()).hexdigest() == digest != before['modules'][name]
    device = read(HERE / 'thor.json')
    managers = read(HERE / 'managers.json')
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert device['manager_sha256'] == managers['native_manager'] != managers['final_manager']
    assert managers['files'] == 294 and managers['changed'] == ['source/tools/serve_recovery/profile_record.py']
    data = (ROOT / 'tools/serve_recovery/profile_record.py').read_bytes()
    assert managers['final_record'] == hashlib.sha256(data).hexdigest() != managers['native_record']
    prefix, actor = data.split(b'\ndef accepted_source(', 1)
    assert actor and managers['prefix_sha256'] == hashlib.sha256(prefix).hexdigest()
    assert set(device['roles']) == {'primary', 'fallback'}
    for name, row in device['roles'].items():
        assert row['package'] == issued[name] and row['before'] == row['after']
        assert row['before']['files'] == 13 and row['reference_stdout_sha256'] == row['stdout_sha256']
        assert row['flags'] == dict(status='PASS', desired='STOPPED', package_verified=True, state_checked=True,
                                    model_actions=False, gpu_queries=False, automatic_start=False, active_grants=False)


if __name__ == '__main__':
    verify()
    print('Verified 14 to 7 opens for identical pinned observations, native checks and the final managed actor.')
