"""Verify retained Thor results. Never access the host control plane in CI."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    return json.loads((HERE / name).read_bytes())


def log(name):
    if name in ('before-guard', 'before-outer'):
        return ''.join(read(name + '.json'))
    return (HERE / (name + '.log')).read_text()


def main():
    observation = read('thor.json')
    issued = read('../serve-inference-contract-release-20261214/issued.json')
    publication = issued['publication']
    assert observation['revision'] == publication['publication_revision'] == 782
    assert observation['release_state'] == publication['desired'] == 'STOPPED'
    assert observation['protected_files'] == 13 and observation['lease_free'] is True
    assert observation['cold_plan_sha256'] == issued['cold']['plan_sha256']
    for key in ('resource_and_install_dirs_before', 'resource_and_install_dirs_after',
                'real_device_filters', 'model_actions'):
        assert observation[key] == 0
    assert set(observation['packages']) == {'primary', 'fallback'}
    for role, data in observation['packages'].items():
        assert data['manifest'] == publication[role]
        assert data['issuer'] == observation['source_before'] != observation['source_after']
    source = 'tools/serve_recovery/cold_authority.py'
    assert sha256((ROOT / source).read_bytes()).hexdigest() == observation['source_after']
    inventory = read('../../../tools/serve_audit/inventory.json')
    assert inventory['sources_sha256'][source] == observation['source_after']
    assert read('inventory.log')['inventory_current'] is True
    previous = log('before-owner')
    assert 'production module already loaded outside sealed source' in previous
    owner = read('after-owner.log')
    assert owner['owner_verified'] is True and owner['host_actions'] == 0
    assert owner['package'] == publication['primary']
    assert owner['sealed_modules'] == [
        'tools.serve_recovery.' + name
        for name in ('bundle', 'child', 'control', 'journal', 'service')
    ] + ['tools.serve_service.package']
    assert log('before-issuer').count('BlockingIOError not raised') == 2
    assert log('before-guard').count('AssertionError: 0 != 75') == 4
    assert 'FAILED (failures=2)' in log('before-outer')
    assert 'original holder' in log('before-outer') and 'released' in log('before-outer')
    passed = set()
    for name, count in [('issuer-smoke', 2), ('issuer-against-host', 18),
                        ('root-owner', 4), ('app', 77)]:
        raw = log(name)
        names = re.findall(r'^test_\w+ \(([^)]+)\) \.\.\. ', raw, re.M)
        assert len(set(names)) == len(names) == count
        assert not passed.intersection(names)
        assert f'Ran {count} tests in ' in raw and '\nOK\n' in raw
        assert '... skipped ' not in raw and 'Warning:' not in raw
        passed.update(names)
    for name in ('recovery_blocks_armed_issuer_before_observation_or_charge',
                 'late_recovery_marker_preserves_original_intent_and_device_budget',
                 'unreadable_recovery_status_aborts_before_scan_or_launch',
                 'blocked_admission_preserves_recovery_owner_and_skips_resource_setup',
                 'owner_adapter_leaves_production_namespace_for_the_verified_package',
                 'actual_installed_root_channel_rejects_unarmed_without_touching_peer',
                 'shared_lease_check_requires_confirmed_absence',
                 'cold_issuer_and_owner_checks_follow_their_callers'):
        assert any(item.endswith('.test_' + name) for item in passed)
    assert len(passed) == 101
    print('101 Thor host tests, two package identities, six pinned production modules')


if __name__ == '__main__':
    main()
