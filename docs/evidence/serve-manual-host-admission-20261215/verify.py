"""Review recorded authorization races offline, without a host invocation."""
from pathlib import Path
import hashlib
import json
import re
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
read = lambda p: json.loads((HERE / p).read_bytes())
thor = read('thor.json')
assert thor['arch'] == 'aarch64' and 'Thor' in thor['model']
assert thor['model_starts'] == thor['systemd_units_installed'] == 0
assert not thor['host_reboot'] and not thor['global_gpu_filter']
published = read('../serve-runtime-safety-release-20261215/issued.json')['publication']
assert thor['registered_revision'] == published['publication_revision'] == 784
for role in ('primary', 'fallback'):
    package = thor['installed'][role]
    assert package['manifest'] == published[role]
    assert package['source'] == thor['installed']['primary']['source']
    assert len(package['source']) == 3
    for path, previous in package['source'].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != previous

for name, count in [('host-admission', 8), ('host-unit', 5), ('host-controls', 3),
                    ('bound', 3), ('device-domain', 21)]:
    output = (HERE / (name + '.log')).read_text()
    assert len(re.findall(r'^test_\w+ .* ok$', output, re.M)) == count
    assert f'Ran {count} tests' in output and output.strip().endswith('OK')
assert 'device-detach-build' in (HERE / 'missing-build.log').read_text()
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']

rearm, disabled, repeat = [False, True], [False], [True]
cases = {
    'rearm_retires_pending_manual_start_while_stopped': ('start', False, [rearm, []]),
    'rearm_retires_pending_manual_enter_while_running': ('enter', False, [rearm, repeat]),
    'native_start_preserves_admission_across_protected_exec': ('start', True, [rearm, repeat]),
    'native_ensure_preserves_admission_across_protected_exec': ('ensure', True, [rearm]),
    'disable_retires_pending_manual_start': ('start', False, [disabled]),
    'native_rearm_retires_pending_ensure': ('ensure', False, [rearm]),
    'native_disable_with_helper_in_flight': ('ensure', False, [disabled]),
    'native_ensure_without_a_trigger': ('ensure', False, [[]]),
}
paths, units = set(), set()
entered = rejected = stale = 0
with tarfile.open(HERE / 'interleavings.tar.gz') as bundle:
    for phase, tests in [('before', list(cases)[:2]), ('initial', list(cases)[2:4]),
                         ('after', list(cases))]:
        log = bundle.extractfile(phase + '/run.log').read()
        if phase == 'after':
            assert log == (HERE / 'host-admission.log').read_bytes()
        else:
            assert log.strip().endswith(b'FAILED (failures=2)')
        for test in tests:
            op, dispatch, edits = cases[test]
            rows = json.load(bundle.extractfile(f'{phase}/test_{test}.json'))
            assert rows[0]['event'] == 'prepared' and rows[0]['model_gpu_starts'] == 0
            paths.add(rows[0]['host'])
            units.update(rows[0]['units'])
            assert rows[-1] == dict(event='cleaned', owned_units_absent=True,
                                    resources_removed=True, existing_host_services_changed=False)
            for obs, action in zip(rows[1:-1], edits if phase == 'after' else [rearm], strict=True):
                assert obs['operation'] == op and obs['native'] and obs['edits'] == action
                assert obs.get('dispatch', False) == dispatch
                assert obs['checkpoint']['bootstrap'] == (None if dispatch else
                                                         dict(selected=False, model_actions=False))
                assert obs['before'] == obs['after'] and len(obs['before']) == 14
                assert obs['initial_enabled'] and obs['final_enabled'] == (action != disabled)
                delta = obs['final_revision'] - obs['initial_revision']
                assert delta == (2 if action == rearm else 1 if action == disabled else 0)
                if phase != 'after' or delta == 0:
                    assert obs['reply'] == dict(status='TEST_RESOURCE_ENTRY', pid=obs['checkpoint']['pid'])
                    assert obs['returncode'] == 0
                    if phase == 'after':
                        entered += 1
                    else:
                        stale += 1
                else:
                    reason = 'host_disabled' if action == disabled else 'host_changed'
                    assert obs['reply'] == dict(status='NO_ACTION', reason=reason, model_actions=False)
                    assert obs['returncode'] == int(op != 'ensure')
                    rejected += 1

assert (stale, entered, rejected) == (4, 4, 7)
assert len(paths) == thor['removed_installations'] == 12
assert len(units) == thor['absent_unit_paths'] == 24
device = read('device-dispatch.json')
assert device['lease'] == 'private CPU fixture' and device['operation'] == 'enter'
assert device['revision'] == [2, 4] and len(device['unchanged']) == 14
assert device['returncode'] == 1
assert device['reply'] == dict(status='NO_ACTION', reason='host_changed', model_actions=False)
print('Four original stale admissions, seven rejected entries, four valid entries, '
      'one rejected device-bound dispatch and 32 supporting tests.')
