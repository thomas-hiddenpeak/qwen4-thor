"""Check the private Thor kernel experiment, both issued CLIs and host test records."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PAIR = HERE.parent / 'serve-inference-contract-release-20261214/registration'
SOURCE = 'tools/serve_recovery/device_domain.py'


def lines(file):
    return [json.loads(line) for line in (HERE/file).read_bytes().splitlines()]


def checked_status(status):
    assert status['pin_present'] is False and status['qualified'] is False
    assert status['launch_authorized'] is False and status['model_actions'] is False
    assert status['charged_total'] == 0


def verify():
    device = json.loads((HERE/'device.json').read_bytes())
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    assert device['devices'] == [dict(major=1, minor=5, all_minors=False)]
    identity = device['identity']
    assert identity['target_cgroup_id'] > 1 and identity['allowed_cgroup_id'] == device['group_id']
    assert identity['target_cgroup_id'] != device['group_id']
    assert identity['link_id'] > 0 and identity['program_id'] > 0
    assert device['before'] == device['allowed'] == device['after'] == 'allowed'
    assert device['parent'] == 'denied' and 'pin remains' in device['refusal']
    actions = [device[k] for k in ('interrupted', 'recovery', 'retry')]
    assert [v['exit'] for v in actions] == [73, 0, 0]
    assert len({v['pid'] for v in actions}) == 3
    assert device['detached_group'] == 0 and device['partial'] == [False, True, False]
    assert device['remaining'] == [False] * 4
    checked_status(device['status'])

    before, after = lines('initial.jsonl'), lines('after.jsonl')
    stages = {'create_group': [True, False], 'remove_group': [False, True]}
    ok = dict(armed=False, model_actions=False)
    for records in (before, after):
        assert len(records) == 2
        assert {v['interrupted_after']: v['initial'] for v in records} == stages
    assert all('FileNotFoundError' in r['error'] and r['remaining'] == r['initial'] for r in before)
    assert all(r['recovery'] == ok and r['remaining'] == [False, False] for r in after)

    packages = json.loads((PAIR/'packages.json').read_bytes())
    plan = json.loads((PAIR/'distribution-plan.json').read_bytes())['roles']
    results = lines('cli.jsonl')
    assert len(results) == 4 and {(r['role'], r['missing']) for r in results} == {
        (role, missing) for role in ('primary', 'fallback') for missing in ('group', 'pins')}
    source = sha256((ROOT/SOURCE).read_bytes()).hexdigest()
    for row in results:
        role = row['role']
        native = gzip.decompress((HERE/(role+'-native.json.gz')).read_bytes())
        assert packages[role]['native_build_sha256'] == sha256(native).hexdigest()
        assert row['helper'] == device['helper_sha256'] == json.loads(native)['device_control_sha256']
        assert row['manifest'] == packages[role]['manifest_sha256']
        assert row['previous'] == plan[role]['files']['source/'+SOURCE] != row['source'] == source
        assert row['start'] == row['retained'] == [row['missing'] == 'pins', row['missing'] == 'group']
        assert row['busy']['code'] == row['issued']['code'] == 1
        assert row['busy']['reply']['category'] == 'BlockingIOError'
        assert row['issued']['reply']['category'] == 'FileNotFoundError'
        assert row['fixed'] == row['again'] == dict(code=0, reply=ok)
        assert row['end'] == [False, False]
        checked_status(row['final'])

    log = (HERE/'host-tests.log').read_text()
    passed = re.findall(r'^test_(\w+) \(tools\.serve_recovery\.test_device_(?:domain|resource)\..*? ok$', log, re.M)
    assert len(set(passed)) == 25 and 'Ran 25 tests' in log and log.endswith('OK\n')
    assert {'partial_creation_requires_empty_original_group_and_valid_lease',
            'orphaned_nonempty_pin_directory_never_recreates_or_removes_anything',
            'retry_after_leaf_removal_preserves_detach_selection_and_charge',
            'disarming_without_either_path_cannot_release_missing_bound_leaf'} <= set(passed)
    print('Thor teardown with process interruption, two packages, four CLI repairs, 25 host tests.')


if __name__ == '__main__':
    verify()
