"""Verify supervised SDK traffic, reversible package identities and the stopped transaction."""
import argparse
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
sys.path.insert(0, str(STAGE))
from verify import check_http, load, sha
from capacity_actor import READER
from tools.evalscope.nvml_process_query import verify_lease_samples

PREVIOUS = STAGE.parent / 'serve-citations-provider-release-20261213'
CLIENTS = STAGE.parent / 'serve-assistant-client-readers-20261213/package-inputs.json'


def check_lease(receipt, raw, expected_pids):
    samples = [json.loads(line) for line in raw.splitlines()]
    verify_lease_samples(receipt, samples)
    assert receipt['status'] == 'COMPLETED' and receipt['child_returncode'] == 0
    assert receipt['lease_inherited_by_child'] and receipt['nvml_session']['worker_reaped']
    assert {pid for row in samples for pid in row['pids']} == expected_pids
    assert not samples[-1]['pids']
    return len(samples)


def managed():
    old, frozen = load(PREVIOUS/'registration/packages.json'), load(CLIENTS)['roles']
    result = load(HERE/'managed.json')
    packages, migrations = load(HERE/'packages.json'), load(HERE/'migrations.json')
    assert result['status'] == 'PASS' and result['physical_revision'] == 772
    assert result['lease_held_for_both'] and result['monitor_reaped']
    assert result['model_starts'] == 2 and result['model_requests'] == 4
    assert result['lease_sha256'] == sha((HERE/'managed-lease.json').read_bytes())
    pids = set()
    with tarfile.open(HERE/'managed.http.tar.gz') as archive:
        def raw(member):
            return archive.extractfile(member).read()
        for role, version in [('primary', '6.34.0'), ('fallback', '7.47.0')]:
            row, pkg, migr = result['packages'][role], packages[role], migrations[role]
            material = load(STAGE/(role+'-material.json'))
            assert pkg['native_source'] == material['source']
            assert row['engine'] == pkg['binary'] == material['engine']
            assert row['manifest'] == pkg['manifest_sha256'] == migr['target']
            assert migr['previous'] == pkg['parent'] == old[role]['manifest_sha256']
            assert migr['model_starts'] == 0 and migr['malformed_refused']
            assert len({migr[k] for k in ('permit_sha256', 'reverse_sha256', 'automatic_reverse_sha256')}) == 3
            assert pkg['profile_sha256'] == load(STAGE/(role+'-verification.json'))['profile_hashes']
            assert row['observed']['business_ready'] and row['observed']['model_generation'] == 1
            assert all(row['cleanup'][key] for key in ('normal_stop','ports_free','owned_processes_gone'))
            pids.add(row['observed']['model_pid'])
            sdk_raw, http_raw = raw(role+'/sdk.json'), raw(role+'/http.json.gz')
            metrics, sdk = row['metrics'], json.loads(sdk_raw)
            assert sha(sdk_raw) == metrics['sdk_capture_sha256'] and sha(http_raw) == metrics['wire_sha256']
            check_http(json.loads(gzip.decompress(http_raw)), sdk)
            assert metrics['distributed_reader_sha256'] == sdk['reader_sha256'] == pkg['client_files'][READER]
            assert metrics['official_node'] == version == sdk['official_node']
            changed = {k for k, pin in old[role]['client_files'].items() if pkg['client_files'][k] != pin}
            assert changed == set(frozen[role]['readers']) and len(pkg['client_files']) == len(old[role]['client_files']) == 13
            for name, delta in frozen[role]['readers'].items():
                assert (old[role]['client_files'][name], pkg['client_files'][name]) == (delta['registered'], delta['candidate'])
            assert metrics['http_requests'] == sdk['requests'] == 13 and metrics['answer_matched']
            for key in ('id','thread','message','step','reason','partial_sha256','final_event','answer','invalid_requests'):
                assert metrics[key] == sdk[key]
        assert len(pids) == 2
        assert check_lease(load(HERE/'managed-lease.json'),raw('nvml-queries.jsonl'),pids) == result['strict_samples']
    assert result['http_requests'] == 26
    return result


def publication():
    service = managed()
    issued, old = load(STAGE/'issued.json'), load(PREVIOUS/'issued.json')
    pub, phase = issued['publication'], issued['source_phase']
    assert issued['previous'] == old['publication'] and issued['status'] == pub['status'] == 'PASS'
    assert pub['publication_revision'] == old['publication']['publication_revision'] + 2
    assert pub['protected_files'] == 13 and pub['desired'] == 'STOPPED' and pub['model_starts'] == 0
    assert pub['profile_budget_preserved']
    packages = load(HERE/'packages.json')
    for role, pkg in packages.items():
        assert pub[role] == pkg['manifest_sha256'] and pkg['manager'] == phase['commit']
    assert pub['engine'] == service['packages']['primary']['engine'] != service['packages']['fallback']['engine']
    assert sha((HERE/'lease.json').read_bytes()) == issued['monitored_registration']['lease_sha256']
    count = check_lease(load(HERE/'lease.json'), gzip.decompress((HERE/'registration-samples.jsonl.gz').read_bytes()), set())
    assert count == issued['monitored_registration']['samples']
    review, host = issued['manager_review'], issued['phase_host_suite']
    assert review['state'] == 'MERGED' and review['headRefOid'] == phase['commit'] and phase['checked']
    assert host['passed'] == host['total'] > 4239 and host['skipped'] == host['failed'] == 0
    timing = issued['delivery_timing']
    assert timing['ci']['headSha'] == phase['commit'] and timing['ci']['conclusion'] == 'success'
    dt = datetime.fromisoformat
    overlap = min(dt(timing['managed']['end']), dt(host['job_completed'])) - max(
        dt(timing['managed']['start']), dt(host['job_started']))
    assert timing['managed_ci_overlap_seconds'] == round(max(0, overlap.total_seconds()), 3)
    qualification = issued['qualification']
    assert qualification['capacity_http_requests'] == load(STAGE/'device.json')['public_requests'] == 56
    assert qualification['managed_http_requests'] == service['http_requests']
    assert issued['required_methods'] == old['required_methods'] == 231 and issued['declared_methods'] == 219
    assert issued['pending_methods'] == old['pending_methods']
    assert issued['day']['checked'] and issued['day']['hours_executed'] == 0 and issued['day']['day_owned_by'] == 'user'
    assert issued['cold']['checked'] and not issued['cold']['actually_executed']
    parallel = HERE / 'parallel-source.json'
    if parallel.is_file():
        source = load(parallel)
        assert source['frozen_manager'] == phase['commit']
        assert source['pr']['state'] == 'MERGED' and source['new_model_starts'] == 0
        assert any(c['name'] == 'host-contracts' and c['conclusion'] == 'SUCCESS'
                   for c in source['checks'])
        files = ('src/server/assistant_run_settings.cpp', 'src/server/responses_input.cpp')
        for role, row in source['native_inputs'].items():
            assert row['sealed_manifest'] == packages[role]['manifest_sha256']
            assert set(row['files']) == set(files)
            assert all(pin['frozen_native_sha256'] != pin['main_sha256']
                       for pin in row['files'].values())
    assert issued['maintenance']['status'] == 'PASS'
    assert all(r['unchanged_bytes_and_inodes'] for r in issued['maintenance']['pools'].values())
    print(f"Verified stopped publication {pub['publication_revision']}, the actual packaged clients and the rollback role.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', nargs='?', choices=('managed', 'publication'), default='publication')
    {'managed': managed, 'publication': publication}[parser.parse_args().scope]()
