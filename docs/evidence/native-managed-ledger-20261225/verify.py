"""Recheck the public, path-free receipt. No live service access."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Enable assertions")
r = json.loads((Path(__file__).parent/'device.json').read_text())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['registered_version'] == 796 and r['registration_changed'] is False
assert r['unchanged_files'] == 3 and r['model_starts'] == 0
assert r['test_cli_search_path'] == '/nonexistent'
assert r['registered'] == dict(policy='q4t-recovery-v1', revision=0,
    service_contract_v2=True, desired='STOPPED', quarantine=None,
    failures_retained=0, roles={name: dict(generation=0, active=False,
        attempts_retained=0) for name in ('controller', 'model', 'gateway')})
assert r['copy'] == dict(synthetic_uuid=True, revision=7, controller_generation=2,
    attempts_retained=1, desired='STOPPED', active=False, prior_reader=True,
    duplicate_denial='unreconciled_grant')
assert set(r['cli_checks']) == {'registered', 'different identity', 'repeated field',
    'unexpected mutation', 'relative path', 'directory alias', 'copy', 'writer busy'}
assert set(r['programs']) == {'q4t', 'q4t-guardian', 'q4t-ingress',
                              'q4t-resource-control', 'q4t-resource-enter'}
assert all(re.fullmatch('[a-f0-9]{64}', v) for v in r['programs'].values())
assert set(r['direct_elf_checks']) == {'engine', 'resource', 'guardian', 'ingress', 'entry'}
assert r['counts']['reference_scenarios'] == 25
assert r['counts']['transition'] == 339 and r['counts']['rejected'] >= 167
assert r['counts']['worker'] == 2 and r['worker_fixture'] == 'private test parent'
assert len(set(r['prior_ledger'])) == 39 and len(set(r['prior_journal'])) == 10
assert set(r['host']) == {'native_' + k + '_contracts' for k in
                           ('model', 'object', 'memory', 'resource_observer', 'service')}
assert r['first_fixture_failure'] == 'missing RUNNING intent after acknowledgement'
assert set(r['filesystem']) >= {
    'mixed writers, locks, short writes, duplicate and conflicting requests',
    'pre-rename process exit, rename failure, lost directory sync, partial freeze',
    'contract fence repair, malformed data and identity rejection',
    'name replacement refused for lock, head and directory',
    'private worker, memory samples, durable grant, timeout and child reap'}
print('PASS managed restart decisions, writer interoperation and stopped registration')
