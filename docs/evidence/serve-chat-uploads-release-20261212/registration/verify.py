"""Check registration, short-run evidence, and the user-owned handoff at issue time."""
import hashlib
import json
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parent


def read(path):
    return json.loads(path.read_bytes())


def main():
    runpy.run_path(str(EVIDENCE / 'verify_delivery.py'))['main']()
    receipt = read(EVIDENCE / 'issued.json')
    current, previous = receipt['publication'], receipt['previous']
    assert current['publication_revision'] == previous['publication_revision'] + 2 == 764
    assert current['status'] == 'PASS' and current['desired'] == 'STOPPED'
    assert current['protected_files'] == 13 and current['profile_budget_preserved']
    correction = read(EVIDENCE / 'schema-correction.json')['programs']
    assert all(current[r] == correction[r]['final_manifest'] for r in ('primary', 'fallback'))
    assert current['engine'] == correction['primary']['binary']
    assert (current['model_starts'], receipt['qualification']['final_declaration_correction_starts']) == (0, 0)
    lease = read(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['nvml_session']['worker_reaped']
    assert hashlib.sha256((HERE / 'lease.json').read_bytes()).hexdigest() == receipt['monitored_registration']['lease_sha256']
    stage = receipt['source_phase']
    assert stage['checked'] and stage['commit'] == read(EVIDENCE / 'packages.json')['source']
    assert receipt['required_methods'] == 231 and receipt['declared_methods'] == 219
    assert receipt['pending_methods'] == read(EVIDENCE / 'packages.json')['pending_methods']
    sample_path = HERE / 'retention-profile.json'
    assert hashlib.sha256(sample_path.read_bytes()).hexdigest() == receipt['retention_profile_sha256']
    report = read(sample_path)
    assert report['inventory'] == receipt['historical_version_inventory']
    assert (report['inventory']['versions'], report['inventory']['distinct_primary_fallback_manifests']) == (18, 36)
    assert (report['inventory']['capacity_members'], report['inventory']['distinct_capacity_files']) == (72, 44)
    sample = report['sample']
    assert receipt['maintenance']['pools']['versions']['archived'] == [sample['cycle']]
    updates = sample['bundle_calls']
    assert len(updates) == 3 and len({r['manifest'] for r in updates}) == 2
    row, = (r for r in sample['top_publication_functions'] if r['function'] == '_validate_live_record')
    assert 0 < row['inclusive_seconds'] <= sample['elapsed_seconds'] and sample['model_starts'] == 0
    from datetime import datetime
    times = receipt['delivery_timing']
    intervals = {}
    for name in ('phase_host_contracts', 'packaged_service_lease', 'stopped_registration_lease'):
        row = times[name]
        start, end = (datetime.fromisoformat(row[k]) for k in ('started', 'finished'))
        assert end > start and abs((end - start).total_seconds() - row['seconds']) < 2
        intervals[name] = (start, end)
    phase, managed = intervals['phase_host_contracts'], intervals['packaged_service_lease']
    overlap = (min(phase[1], managed[1]) - max(phase[0], managed[0])).total_seconds()
    assert abs(overlap - times['overlap_seconds']) < .002 and overlap > 0
    day, cold = receipt['day'], receipt['cold']
    assert day['checked'] and day['day_owned_by'] == 'user' and day['hours_executed'] == day['model_starts'] == 0
    assert day['package']['manifest_sha256'] == current['primary'] and day['disk_preflight']['ready']
    assert cold['checked'] and not cold['actually_executed'] and not cold['host_units_modified']
    print('Verified stopped registration, 13 preserved state files, paired program identities and prepared operator handoff.')


if __name__ == '__main__':
    main()
