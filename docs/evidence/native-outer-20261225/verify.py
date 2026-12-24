"""Replay the redacted device assertions without touching any installation."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Enable assertions")
base = Path(__file__).resolve().parent
r = json.loads((base/'device.json').read_bytes())
prior = json.loads((base/'../native-managed-ledger-20261225/device.json').read_bytes())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['registered_version'] == 796 and not r['registration_changed']
assert not r['model_starts'] and r['boot_fixture'] == 'synthetic'
assert r['test_cli_search_path'] == '/nonexistent' and r['unchanged_files'] == 7
assert r['registered'] == dict(prior['registered'], outer=dict(
    format='q4t-outer-recovery-v1', revision=1, enabled=True, charged_total=0,
    recent_starts=0, protected=False, unresolved_attempt=False, model_actions=False,
    device_authorized=False, initialization_complete=True, automatic_start=False))
assert set(r['cli_checks']) == {'joint', 'core only', 'foreign service',
                                'duplicate', 'unknown mode', 'relative', 'alias'}
assert set(r['programs']) == set(prior['programs'])
assert all(re.fullmatch('[a-f0-9]{64}', v) for v in r['programs'].values())
assert set(r['direct_elf_checks']) == set(prior['direct_elf_checks'])
assert r['core'] == prior['counts'] and set(r['host']) == set(prior['host'])
assert r['counts'] == [448, 69] and len(set(r['reference'])) == 20
assert r['resource'] == [9, 91] and r['selection'] == [482, 175]
assert len(set(r['profile_runtime'])) == 7
assert r['first_link'] == 'duplicate resource reader in observer test'
assert r['first_stale'] == dict(allowed=True, serial=4, model_starts=0)
assert r['ancestor'] == dict(mode='0100', unprivileged=True, prior_core=True,
    prior_joint=False, final_core=True, final_joint=True, commit=True)
assert set(r['outer']) >= {
    'traversal-only parent, original reader, combined check and commit',
    'stale decision refused beyond both history windows',
    'same-writer v2 check, earlier joint inspection grants no rights',
    'old pending commit, altered receipt and price, no redelivery',
    'simulated reboot checkpoints, partial retirement, binding False',
    'simulated reboot checkpoints, partial retirement, binding True'}
print('PASS managed outer protection, cross-boot checkpoints and joint inspection')
