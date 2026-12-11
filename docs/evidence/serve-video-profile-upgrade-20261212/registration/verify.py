"""Verify the real stopped transaction, both package roles and the retained upgrade manager."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[1]
VIDEO = EVIDENCE/'serve-video-software-codecs-20261211'


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def main():
    current = read(VIDEO/'issued.json'); pub = current['publication']
    original = read(EVIDENCE/'serve-chatkit-feedback-visibility-20261211/issued.json')['publication']
    packages = read(VIDEO/'packages.json')['programs']
    repair = read(HERE.parent/'measured.json'); receipt = read(HERE/'transfer.json')
    require(current['status'] == 'PASS' and current['previous'] == original and
            pub['publication_revision'] == original['publication_revision'] + 2 == 762, 'Registered lineage')
    for role in ('primary','fallback'):
        require(pub[role] == packages[role]['manifest'] == repair['roles'][role]['corrected']['candidate'] and
                original[role] == packages[role]['parent'], 'Exact qualified package')
    require(pub['primary'] != pub['fallback'] and pub['engine'] == packages['primary']['binary'], 'Selected engine')
    require(receipt['observed'] == pub and pub['desired'] == 'STOPPED' and pub['model_starts'] == 0
            and pub['protected_files'] == 13 and pub['profile_budget_preserved'], 'Customer state and recovery budget')
    require(receipt['issued_sha256'] == sha(VIDEO/'issued.json') and receipt['repair_sha256'] == sha(HERE.parent/'measured.json'), 'Evidence identity')
    entry = receipt['entry']; failed = repair['failed_publication']
    require(entry['previous'] == 760 and entry['snapshot'] == repair['native_manager'] and entry['executable'] == pub['engine'], 'Qualified standalone management entry')
    require(entry['request'] == receipt['original_request'] and entry['source_review'] == receipt['source']['url']
            and entry['source'] == receipt['source']['headRefOid'] and receipt['source']['state'] == 'MERGED', 'Original transaction and integrated source')
    phase = receipt['integrated_phase']
    binding = receipt['phase_binding']
    require(phase['checked'] and phase['commit'] == binding['candidate'] == binding['review']['headRefOid']
            and binding['review']['state'] == 'MERGED' and phase['attempt'] >= 1, 'Exact integrated release candidate')
    require(binding['manager_source'] == entry['source'] and binding['manager_manifest'] == entry['snapshot']
            and binding['unchanged_manager_files'] == 294 and
            all(row['corrected']['migration_reader'] == binding['migration_reader_sha256'] for row in repair['roles'].values()),
            'Same installed manager in the corrected candidate')
    require(set(binding['changed_paths']) == {'docs/STATUS.md', 'docs/log/2026-12-12.md', 'tools/ci/check_change.py',
            'tools/ci/test_check_change.py', 'tools/serve_audit/check_inventory.py', 'tools/serve_audit/inventory.json'}
            and binding['first_run_failed_step'] == 'Check serve surface inventory freshness'
            and binding['first_run'] != phase['run'], 'Retained failed phase and scoped audit correction')
    require(failed['status'] == 'COMMAND_FAILED' and not failed['new_intent_written'] and failed['monitor'] == 'OK', 'Retained initial refusal')
    lease = receipt['transfer_lease']
    require(lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child'] and
            lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped'] and
            lease['nvml_session']['completed_queries'] == receipt['strict_samples'] > 0 and receipt['nonempty_compute_samples'] == 0,
            'Strict monitor and stopped transaction')
    require(current['required_methods'] == 231 and current['declared_methods'] == 219 and len(current['pending_methods']) == 12,
            'Unfinished methods retained')
    print('Verified the original stopped transaction, its corrected manager and both registered package identities.')


if __name__=='__main__':
    main()
