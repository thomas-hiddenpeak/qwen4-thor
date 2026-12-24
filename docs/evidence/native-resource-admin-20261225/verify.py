"""Verify the published admin test scope without requiring administrator rights."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
base = Path(__file__).resolve().parent
r = json.loads((base/'device.json').read_bytes())
prior = json.loads((base/'../native-sampling-20261225/device.json').read_bytes())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['test_cli_search_path'] == '/nonexistent' and r['direct_elf_checks'] == 4
assert not any(r[x] for x in ['model_starts', 'registration_changed', 'host_reboot'])
assert r['previous_boot_fixture'] == 'synthetic' and r['installation'] == 'disposable'
assert r['kernel'] == 'cgroup-v2' and r['pre_audit_rejected']
assert set(r['programs']) == {*prior['programs'], 'q4t-resource-control'}
for name, digest in r['programs'].items():
    assert re.fullmatch('[0-9a-f]{64}', digest)
    if name in ['q4t-guardian', 'q4t-ingress']:
        assert digest == prior['programs'][name]
assert not r['launcher_loader_imports']
assert set(r['needed']) == {'libstdc++.so.6', 'libgcc_s.so.1', 'libc.so.6',
                            'ld-linux-aarch64.so.1'}
assert set(r['early_failures']) == {'test_native_to_legacy_and_back',
    'test_active_removal_does_not_signal', 'test_private_write_interruption',
    'test_simulated_boot_renewal', 'test_empty_bootstrap_prefix',
    'test_interruption_before_opening_private_temporary',
    'test_oversized_escaped_binding', 'test_invalid_path_encoding',
    'test_revocation_budget'}
assert set(r['early_failures']) <= set(r['admin']) and len(set(r['admin'])) == 15
assert r['device'] == prior['device'] and r['contracts'] == prior['contracts']
print('PASS independent resource administration, removal, continuity and direct imports')
