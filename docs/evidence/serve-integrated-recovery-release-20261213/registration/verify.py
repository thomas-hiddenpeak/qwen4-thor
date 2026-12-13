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

PREVIOUS = STAGE.parent / 'serve-assistants-terminal-release-20261213'
FREEZE = STAGE.parent / 'serve-host-trigger-admission-20261213/release-inputs.json'


def check_lease(receipt, raw, expected_pids):
    samples = [json.loads(line) for line in raw.splitlines()]
    verify_lease_samples(receipt, samples)
    assert receipt['status'] == 'COMPLETED' and receipt['child_returncode'] == 0
    assert receipt['lease_inherited_by_child'] and receipt['nvml_session']['worker_reaped']
    assert {pid for row in samples for pid in row['pids']} == expected_pids
    assert not samples[-1]['pids']
    return len(samples)


def managed():
    old, frozen = load(PREVIOUS/'registration/packages.json'), load(FREEZE)['roles']
    result = load(HERE/'managed.json')
    packages, migrations = load(HERE/'packages.json'), load(HERE/'migrations.json')
    assert result['status'] == 'PASS' and result['physical_revision'] == 774
    assert result['lease_held_for_both'] and result['monitor_reaped']
    assert result['model_starts'] == 2 and result['model_requests'] == 10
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
            assert not changed and len(pkg['client_files'])==frozen[role]['matching_client_readers']==13
            assert set(pkg['service_sources'])==set(frozen[role]['service_delta'])|{'tools/serve_recovery/profile_live_reuse.py'}
            assert metrics['http_requests']==sdk['requests']==17 and metrics['model_requests']==5 and metrics['answer_matched']
            assert metrics['paragraphs']==sdk['paragraphs']==4 and metrics['visual']==sdk['visual']
            for key in ('id','thread','message','step','reason','handover_sha256','continuation','final_event','answer','invalid_requests'):
                assert metrics[key] == sdk[key]
        assert len(pids) == 2
        assert check_lease(load(HERE/'managed-lease.json'),raw('nvml-queries.jsonl'),pids) == result['strict_samples']
    assert result['http_requests'] == 34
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
    binding=issued['phase_source_binding']
    declared=load(STAGE/'phase-repair/verification.json')
    assert sha((STAGE/'phase-repair/verification.json').read_bytes())==binding['declaration_sha256']
    diff=binding['source_diff']
    old_reconstruction='docs/evidence/serve-realtime-mcp-binding-delivery-20261120/reconstruct.py'
    repair='docs/evidence/'+STAGE.name+'/phase-repair/'
    assert set(diff)=={'docs/STATUS.md','docs/log/2026-12-13.md',old_reconstruction,
                       'tools/serve_recovery/test_profile_mcp.py',repair+'verification.json',
                       repair+'verify.py',repair+'change-validation.json'}
    tree=binding['unchanged_git_tree']
    assert tree['entries']>1000 and len(bytes.fromhex(tree['sha256']))==32
    assert binding['packages']==declared['sealed_candidate'] and binding['shipping_manager']==declared['shipping_manager']
    assert binding['previous_phase']['conclusion']=='failure' and binding['previous_phase']['commit']==binding['shipping_manager']
    assert binding['phase_candidate']==phase['commit']==binding['qualification_review']['headRefOid']
    assert binding['qualification_review']['state']=='MERGED'
    for role, pkg in packages.items():
        assert pub[role]==pkg['manifest_sha256']==binding['packages'][role]['manifest_sha256']
        assert pkg['binary']==binding['packages'][role]['binary'] and pkg['manager']==binding['shipping_manager']
    assert pub['engine'] == service['packages']['primary']['engine'] != service['packages']['fallback']['engine']
    assert sha((HERE/'lease.json').read_bytes()) == issued['monitored_registration']['lease_sha256']
    count = check_lease(load(HERE/'lease.json'), gzip.decompress((HERE/'registration-samples.jsonl.gz').read_bytes()), set())
    assert count == issued['monitored_registration']['samples']
    review, host = issued['manager_review'], issued['phase_host_suite']
    assert review['state'] == 'MERGED' and review['headRefOid'] == binding['shipping_manager'] and phase['checked']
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
    import importlib.util
    def load_verifier(name):
        spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'))
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    opt=load_verifier('verify_optional').check()
    assert opt['ordinary_primary']==pub['primary'] and opt['engine_sha256']==pub['engine']
    readers=load_verifier('sdk_readback')
    assert readers.inspect('managed')==40 and readers.inspect('typed')==20
    assert issued['sdk_replay']=={'streams':60,'network_requests':0,'new_model_starts':0}
    assert issued['optional_private_profile']['manifest_sha256']==opt['manifest_sha256']
    cursor=issued['stored_visual_cursor']
    assert load_verifier('cursor_verify').verify()==cursor['native_cpu_gets']==36
    assert cursor['new_model_starts']==0 and cursor['roles']==2 and cursor['node_versions']==2
    assert cursor['captures']==sha((HERE/'cursor-http.json.gz').read_bytes())
    assert cursor['journals']==sha((HERE/'cursor-records.tar.gz').read_bytes())
    sources=load(HERE/'source-reuse.json')
    assert sources['manager']==binding['shipping_manager']
    for role,pkg in packages.items():
        row=sources['roles'][role]
        assert row['manifest']==pkg['manifest_sha256'] and row['engine']==pkg['binary']
        for name,case in row['cases'].items():
            assert sha((STAGE.parent/name/'change-validation.json').read_bytes())==case['receipt_sha256']
        assert not row['cases']['serve-host-trigger-admission-20261213']['changed']
        assert row['cases']['serve-handover-writing-20261213']['changed']==['src/server/chat_prompt.cpp','src/server/responses_input.cpp']
    assert issued['maintenance']['status'] == 'PASS'
    assert all(r['unchanged_bytes_and_inodes'] for r in issued['maintenance']['pools'].values())
    print(f"Verified stopped publication {pub['publication_revision']}, the actual packaged clients and the rollback role.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope', nargs='?', choices=('managed', 'publication'), default='publication')
    {'managed': managed, 'publication': publication}[parser.parse_args().scope]()
