"""Verify the delivered identities, original managed wire captures and stopped registration."""
import hashlib
import json
from datetime import datetime
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PUBLIC = HERE.parent
sys.path.insert(0, str(PUBLIC))
from verify_managed import verify_managed


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_issue():
    verify_managed()
    receipt = read(PUBLIC/'issued.json')
    now, old = receipt['publication'], receipt['previous']
    assert old['publication_revision'] == 764 and now['publication_revision'] == old['publication_revision'] + 2
    assert now['profile_budget_preserved'] and now['protected_files'] == 13
    assert now['desired'] == 'STOPPED' and now['model_starts'] == 0 and now['status'] == 'PASS'
    assert now['previous_profile_revision'] == old['profile_revision']
    assert now['version_revision'] == old['version_revision'] + 1
    packages = read(PUBLIC/'packages.json')
    for role in ('primary', 'fallback'):
        assert now[role] == packages[role]['manifest_sha256']
        assert old[role] == packages[role]['parent']
        for path, digest in receipt['shipped_readers'].items():
            assert digest == packages[role]['client_files'][path]
        bound_modules = packages[role]['service_sources']
        recorded = receipt['shipped_maintenance_modules']
        assert len(recorded.keys() & bound_modules.keys()) >= 5
        for path in recorded.keys() & bound_modules.keys():
            assert recorded[path] == bound_modules[path]
    assert len(receipt['shipped_readers']) == 3
    assert now['engine'] == packages['primary']['binary'] and now['primary'] != now['fallback']
    shell = receipt['default_shell']
    assert shell['distribution_sha256'] == packages['primary']['shell']['distribution_sha256']
    assert shell['source_inventory'] == packages['primary']['shell']['source_manifest_sha256']
    assert len(shell['generation']) == 64 and shell['target'] == 'service/engine/hosted-shell'
    qualification = receipt['qualification']
    for link, name in [('managed_sha256', 'managed.json'), ('capacity_sha256', 'device.json'),
                       ('schema_sha256', 'schema-checks.json')]:
        assert qualification[link] == sha(PUBLIC/name)
    assert qualification['capacity_generations'] == 4 and qualification['managed_generations'] == 2
    assert qualification['incomplete_capacity_starts'] == 1
    assert receipt['declared_methods'] == 219 and receipt['required_methods'] == 231 and len(receipt['pending_methods']) == 12
    assert receipt['source_phase']['checked'] and receipt['source_phase']['commit'] == receipt['source_reviews'][-1]['head']
    assert receipt['source_phase']['run'].endswith('/48936484601')
    host = receipt['phase_host_suite']
    assert host['native_passed'] == host['native_total'] == 4220 and host['native_skipped'] == 0
    assert host['ctest_passed'] == host['ctest_total'] == 65
    correction = receipt['retained_after_fixture_correction']
    assert correction['product'] == receipt['source_reviews'][0]['head']
    assert correction['phase_source'] == receipt['source_reviews'][-1]['head']
    assert correction['qualified_inputs'] == 1913 and len(correction['changed_paths']) == 20
    intervals = receipt['delivery_timing']
    for row in intervals.values():
        elapsed = datetime.fromisoformat(row['end']) - datetime.fromisoformat(row['start'])
        assert row['seconds'] == round(elapsed.total_seconds(), 2) and elapsed.total_seconds() > 0
    assert intervals['first_phase']['conclusion'] == 'failure'
    assert intervals['first_phase']['sha'] == correction['product']
    assert intervals['corrected_phase']['conclusion'] == 'success'
    assert intervals['corrected_phase']['sha'] == correction['phase_source']
    assert intervals['first_phase']['overlap_with_managed_seconds'] > 0
    assert intervals['corrected_phase']['overlap_with_managed_seconds'] == 0
    maintenance = receipt['maintenance']
    assert maintenance['model_starts'] == 0 and maintenance['unchanged']
    assert set(maintenance['pools']) == {'intents', 'versions', 'generations'}
    for row in maintenance['pools'].values():
        assert row['unchanged_bytes_and_inodes'] and len(row['archived']) == 1
    lease = read(HERE/'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['nvml_session']['worker_reaped']
    assert receipt['monitored_registration']['lease_sha256'] == sha(HERE/'lease.json')
    assert receipt['monitored_registration']['samples'] > 0
    assert receipt['day']['hours_executed'] == 0 and receipt['day']['day_owned_by'] == 'user'
    assert receipt['day']['package']['manifest_sha256'] == now['primary']
    assert receipt['day']['checked'] and receipt['day']['disk_preflight']['ready']
    assert receipt['cold']['checked'] and not receipt['cold']['actually_executed']


if __name__ == '__main__':
    verify_issue()
    print('Verified the paired release, actual stopped registration, preserved state and user-run soak handoff.')
