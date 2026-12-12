"""Replay the public provider, managed Assistants and stopped-registration evidence."""
import argparse
import gzip
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
sys.path.insert(0, str(STAGE))
from verify import check_http, load, sha
from tools.evalscope.nvml_process_query import verify_lease_samples

ROLES = ('primary', 'fallback')
PREVIOUS = STAGE.parent / 'serve-python-runtime-release-20261212/issued.json'


def member(archive, name):
    with archive.extractfile(name) as stream:
        return stream.read()


def check_lease(receipt, raw, expected_pids):
    samples = [json.loads(line) for line in raw.splitlines()]
    verify_lease_samples(receipt, samples)
    assert receipt['status'] == 'COMPLETED' and receipt['child_returncode'] == 0
    assert receipt['lease_inherited_by_child'] and receipt['nvml_session']['worker_reaped']
    assert {pid for row in samples for pid in row['pids']} == expected_pids
    assert not samples[-1]['pids']
    return len(samples)


def provider():
    result = load(HERE / 'provider.json')
    original = STAGE.parent / 'serve-public-project-provider-20261213/http.json.gz'
    prior = json.loads(gzip.decompress(original.read_bytes()))['upstream-error']
    assert result['provider_statuses'] == [401, 401] and result['protected_unchanged']
    assert set(result['roles']) == set(ROLES)
    with tarfile.open(HERE / 'provider.http.tar.gz') as archive:
        pids = set()
        for role in ROLES:
            job = result['roles'][role]
            material = load(STAGE / (role + '-material.json'))
            assert job['status'] == 'PASS' and job['role'] == role and job['model_exit'] == 0
            assert job['ports_free'] and job['registered_unchanged'] and job['starts'] == 1
            assert job['engine'] == material['engine'] and job['protocol'] == material['protocol']
            assert job['ingress'] == material['ingress']
            pids.add(job['pid'])
            prefix = role + '/'
            raw = member(archive, prefix + 'http.json.gz')
            customer = member(archive, prefix + 'sdk.json')
            assert sha(raw) == job['wire_sha256'] and sha(customer) == job['customer_sha256']
            caps = member(archive, prefix + 'capabilities.wire')
            assert sha(caps) == job['capabilities'] and json.loads(caps)['responses']['shell']['hosted']['network'] == 'allowlist'
            assert sha(member(archive, prefix+'settings.wire')) == job['configuration']
            wire, sdk = json.loads(gzip.decompress(raw)), json.loads(customer)
            hooks = json.loads(member(archive, prefix + 'provider-sdk.json'))
            assert hooks['sdk'] == sdk['sdk'] == '3.55.1' and hooks['expected_error']
            assert hooks['attempts'] == [dict(status=502, retry='false', body=prior)]
            assert sha(prior.encode()) == sdk['public_error_sha256'] and wire['provider-rejection'] == prior
            assert sdk['posts'] == 1 and sdk['retry'] == 'false'
            assert json.loads(wire['workspace'])['id'] == sdk['container']
            assert not json.loads(wire['files'])['data'] and sdk['rollback_files'] == 0
            answer = json.loads(wire['chat'])['choices'][0]['message']['content'].strip()
            assert answer == sdk['independent_answer'] == '42'
            assert sdk['requests'] == len(wire) == 4 and job['http_calls'] == 5
            assert sdk['model_requests'] == job['model_requests'] == 2
        assert len(pids) == 2
        check_lease(load(HERE/'provider-lease.json'), member(archive,'nvml-queries.jsonl'), pids)
    return result


def managed():
    prior = load(PREVIOUS)['publication']
    result = load(HERE/'managed.json')
    packages, migrations = load(HERE/'packages.json'), load(HERE/'migrations.json')
    assert result['status'] == 'PASS' and result['physical_revision'] == prior['publication_revision'] == 770
    assert result['lease_held_for_both'] and result['monitor_reaped'] and result['model_starts'] == result['model_requests'] == 2
    assert result['lease_sha256'] == sha((HERE/'managed-lease.json').read_bytes())
    pids, total = set(), 0
    with tarfile.open(HERE/'managed.http.tar.gz') as archive:
        for role in ROLES:
            row, pkg, migr = result['packages'][role], packages[role], migrations[role]
            material = load(STAGE / (role+'-material.json'))
            assert pkg['native_source'] == material['source'] and row['engine'] == pkg['binary'] == material['engine']
            assert row['manifest'] == pkg['manifest_sha256'] == migr['target']
            assert migr['previous'] == pkg['parent'] == prior[role] and migr['malformed_refused']
            assert migr['model_starts'] == 0 and pkg['reader_count'] == len(pkg['client_files']) == 13
            assert pkg['profile_sha256'] == load(STAGE / (role+'-verification.json'))['profile_hashes']
            assert row['observed']['business_ready'] and row['observed']['model_generation'] == 1
            assert all(row['cleanup'][key] for key in ('normal_stop','ports_free','owned_processes_gone'))
            pids.add(row['observed']['model_pid'])
            prefix = role + '/'
            raw, customer, reader = [member(archive,prefix+n) for n in ('http.json.gz','sdk.json','reader.json')]
            metrics = row['metrics']
            assert sha(raw) == metrics['wire_sha256'] and sha(customer) == metrics['sdk_capture_sha256']
            assert sha(reader) == metrics['official_reader_sha256']
            sdk, official = json.loads(customer), json.loads(reader)
            check_http(json.loads(gzip.decompress(raw)), sdk, prior)
            assert sdk['source_sha256'] == sha(PREVIOUS.read_bytes()) and sdk['revision'] == metrics['revision'] == 770
            assert all(official[k] == sdk[k] for k in ('id','thread','message','answer','citation'))
            assert official['version'] == metrics['official_node'] == ('6.34.0' if role == 'primary' else '7.47.0')
            assert official['requests'] == 1 and metrics['http_requests'] == sdk['requests'] + 1
            assert metrics['final_event'] == 'thread.run.completed' and metrics['stored_matches'] and metrics['answer_matched']
            total += metrics['http_requests']
        assert check_lease(load(HERE/'managed-lease.json'),member(archive,'nvml-queries.jsonl'),pids) == result['strict_samples']
    assert len(pids) == 2 and total == result['http_requests']
    return result


def publication():
    service, network = managed(), provider()
    issued, old = load(STAGE/'issued.json'), load(PREVIOUS)
    pub = issued['publication']
    assert issued['previous'] == old['publication'] and issued['status'] == pub['status'] == 'PASS'
    assert pub['publication_revision'] == old['publication']['publication_revision'] + 2
    assert pub['protected_files'] == 13 and pub['desired'] == 'STOPPED' and pub['model_starts'] == 0
    assert pub['profile_budget_preserved']
    for role in ROLES:
        pkg = load(HERE/'packages.json')[role]
        assert pub[role] == pkg['manifest_sha256'] and pkg['manager'] == issued['source_phase']['commit']
    assert pub['engine'] == service['packages']['primary']['engine']
    assert sha((HERE/'lease.json').read_bytes()) == issued['monitored_registration']['lease_sha256']
    count = check_lease(load(HERE/'lease.json'),gzip.decompress((HERE/'registration-samples.jsonl.gz').read_bytes()),set())
    assert count == issued['monitored_registration']['samples']
    publish_gate = issued['manager_review']
    assert publish_gate['state'] == 'MERGED' and publish_gate['headRefOid'] == issued['source_phase']['commit']
    assert issued['source_phase']['checked'] and issued['phase_host_suite']['failed'] == issued['phase_host_suite']['skipped'] == 0
    assert issued['phase_host_suite']['passed'] == issued['phase_host_suite']['total'] > 4239
    ready = load(HERE/'parallel-ready.json')
    assert ready['phase_commit'] == publish_gate['headRefOid'] and ready['phase_run'] == issued['source_phase']['run']
    assert ready['phase_state'] == 'in_progress' and ready['active_steps'] == ['Run all public host contracts']
    assert ready['installed_revision'] == old['publication']['publication_revision'] and not any(ready['active_processes'].values())
    assert ready['desired'] == 'STOPPED' and ready['managed_sha256'] == sha((HERE/'managed.json').read_bytes())
    assert ready['provider_sha256'] == sha((HERE/'provider.json').read_bytes())
    q = issued['qualification']
    assert q['capacity_http_requests'] == load(STAGE/'device.json')['public_requests']
    assert q['managed_http_requests'] == service['http_requests']
    assert q['provider_public_requests'] == sum(r['http_calls'] for r in network['roles'].values())
    assert q['provider_sha256'] == sha((HERE/'provider.json').read_bytes())
    assert issued['required_methods'] == old['required_methods'] == 231
    assert issued['declared_methods'] == 219 and issued['pending_methods'] == old['pending_methods']
    projection = load(HERE/'projection.json')
    assert projection['schema_sha256'] == issued['method_reference']['official']
    assert projection['wire_sha256'] == sha((STAGE/'capacity.wire.tar.gz').read_bytes())
    assert projection['cases'] == 70 and not projection['findings']
    assert issued['day']['checked'] and issued['day']['hours_executed'] == 0 and issued['day']['day_owned_by'] == 'user'
    assert issued['cold']['checked'] and not issued['cold']['actually_executed']
    assert issued['maintenance']['status'] == 'PASS' and all(r['unchanged_bytes_and_inodes'] for r in issued['maintenance']['pools'].values())
    print(f"Verified stopped revision {pub['publication_revision']} and its independent rollback.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', nargs='?', choices=('provider','managed','publication'), default='publication')
    args = parser.parse_args()
    {'provider':provider, 'managed':managed, 'publication':publication}[args.scope]()
