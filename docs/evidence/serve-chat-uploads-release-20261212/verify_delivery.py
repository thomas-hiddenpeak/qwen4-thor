"""Verify the sealed service transactions and the separate capacity evidence."""
import base64
import copy
import gzip
import hashlib
import json
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-video-software-codecs-20261211'
CAPACITY = runpy.run_path(str(HERE / 'verify.py'))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def check_schema_correction(managed, packages):
    correction = read(HERE / 'schema-correction.json')
    archive = (HERE / 'message-schemas.json.gz').read_bytes()
    assert sha(archive) == correction['schema_archive']
    texts = json.loads(gzip.decompress(archive))
    old, new = (json.loads(texts[v]) for v in ('measured', 'final'))
    removed = {'if': {'required': ['content'], 'properties': {'content': {
        'type': 'array', 'contains': {'$ref': '#/$defs/refusalPart'}}}},
        'then': {'properties': {'content': {'maxItems': 1, 'items': {'$ref': '#/$defs/refusalPart'}}}}}
    normalized = copy.deepcopy(old)
    normalized['$defs']['message']['allOf'].remove(removed)
    assert normalized == new
    preflight = read(HERE / 'preflight.json')['results']
    seals = read(HERE / 'registration/seal-preflight.json')
    assert seals['source'] == correction['phase_source'] and seals['model_starts'] == 0
    for role, report in correction['programs'].items():
        actual = managed['packages'][role]
        assert report['measured_manifest'] == actual['package'] == packages['packages'][role]['manifest']
        assert report['final_manifest'] != report['measured_manifest'] and report['binary'] == actual['binary']
        assert report['changed_engine_members'] == ['declarations/schemas/message.json','q4t.release.json']
        assert report['previous_message_schema'] == sha(texts['measured'].encode())
        assert report['final_message_schema'] == sha(texts['final'].encode())
        assert report['check'] == {'package_verified': True, 'state_checked': True, 'desired': 'STOPPED',
                                   'automatic_start': False, 'model_actions': False, 'gpu_queries': False}
        assert report['new_schema_accepted'] == report['old_schema_rejected'] == len(report['observed_cases']) == 7
        assert report['new_negative_cases'] == 14 and report['additional_model_starts'] == 0
        assert len(report['verified_public_schemas']) == 11
        planned = preflight[role]
        measured, final = (seals['roles'][role][k] for k in ('measured', 'final'))
        assert measured == {'manifest': report['measured_manifest'], 'returncode': 1,
                            'difference': 'schemas/message.json'}
        assert final['manifest'] == report['final_manifest']
        assert final['schemas'] == {name: row['candidate'] for name, row in planned['schemas'].items()}
        assert planned['program_identity'] == 'changed' and planned['candidate_protocol'] == report['protocol']
        assert planned['schemas']['schemas/message.json']['candidate'] == report['final_message_schema']
        assert {n for n,v in planned['schemas'].items() if v['changed']} == {
            'schemas/message.json', 'schemas/application.json', 'schemas/openapi.json'}


def main():
    CAPACITY['main']()
    source = (PREVIOUS / 'issued.json').read_bytes()
    previous = json.loads(source)
    device = read(HERE / 'device.json')
    managed = read(HERE / 'managed.json')
    packages = read(HERE / 'packages.json')
    raw = (HERE / 'managed.http.json.gz').read_bytes()
    results = json.loads(gzip.decompress(raw))
    assert sha(raw) == managed['capture_sha256']
    assert managed['lease_sha256'] == sha((HERE / 'managed-lease.json').read_bytes())
    lease = read(HERE / 'managed-lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert set(results) == set(packages['packages']) == {'primary', 'fallback'}
    assert managed['protected_files'] == 20 and managed['physical_revision'] == 762
    assert (managed['starts'], managed['model_requests'], managed['public_requests']) == (2, 6, 24)
    assert (packages['required_methods'], packages['declared_success']) == (231, 219)
    assert packages['pending_methods'] == previous['pending_methods']
    revisions = set()
    for role, case in managed['packages'].items():
        bundle = packages['packages'][role]
        cap = device['programs'][role]
        assert bundle['parent'] == previous['publication'][role]
        assert bundle['binary'] == cap['engine'] == case['binary']
        assert bundle['native_source'] == cap['source'] and bundle['protocol'] == cap['protocol']
        assert bundle['manifest'] == case['package'] and bundle['service_files'] == 170
        assert len(bundle['client_files']) == bundle['reader_count'] == 13
        assert bundle['engine_source_files'] == 20 and bundle['native_helper_files'] == 86
        assert bundle['models'] == 223 and bundle['ingress'] == cap['ingress']
        assert set(bundle['service_changes']) == {'tools/serve_recovery/profile_migration.py', 'tools/serve_recovery/profile_live_reuse.py'}
        assert set(bundle['declaration_changes']) == {'schemas/application.json', 'schemas/openapi.json', 'configuration.json', 'capabilities.json'}
        assert bundle['capacity_records'] == read(HERE / (role + '-verification.json'))['profile_hashes']
        metrics = case['metrics']
        health = case['observed']
        assert health['business_ready'] and health['model_generation'] == 1
        cleanup = case['cleanup']
        assert cleanup['normal_stop'] and cleanup['ports_free'] and cleanup['owned_processes_gone']
        assert cleanup['models'] == [[health['model_pid'], health['model_start_ticks']]]
        exchange = results[role]
        sdk = json.loads(exchange['sdk'])
        assert sdk['mode'] == 'full' and sdk['version'] == metrics['official_node']
        assert sdk['version'] == ('6.34.0' if role == 'primary' else '7.47.0')
        assert metrics['sdk_capture_sha256'] == sha(exchange['sdk'].encode())
        body = base64.b64decode(exchange['http_gz'], validate=True)
        assert sha(body) == metrics['wire_sha256']
        CAPACITY['check_http'](json.loads(gzip.decompress(body)), sdk, source)
        assert metrics['http_requests'] == sdk['requests'] == 12 and metrics['model_requests'] == 3
        assert metrics['answers'] == {'json': sdk['json_answer'], 'sse': sdk['stream_answer']}
        revisions.add((case['package'], bundle['binary']))
    assert len(revisions) == 2
    assert len({v for _, v in revisions}) == 2
    check_schema_correction(managed, packages)
    print('Verified two sealed service lifecycles, six model generations, paired SDKs and retained API gaps.')


if __name__ == '__main__':
    main()
