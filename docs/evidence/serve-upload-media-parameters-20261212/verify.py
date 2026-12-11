"""Verify native Uploads, reopened file metadata and the SDK's received bytes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit.upload_receipt import require


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def request_digest(value):
    return sha(json.dumps(value, separators=(',', ':')).encode())


def verify_native():
    build = read(HERE / 'build.json')
    prior = read(HERE.parent / 'serve-chat-mixed-history-20261212/build.json')
    require(build['baseline_host_sha256'] == prior['host_tests_sha256'] and
            build['candidate_host_sha256'] != build['baseline_host_sha256'], 'Unexpected baseline')
    for path, digest in build['changed_native_sources'].items():
        require(sha((ROOT / path).read_bytes()) == digest, 'Changed native source: ' + path)
    raw = (HERE / 'native.txt').read_bytes()
    lines = raw.decode().splitlines()
    passed = [line.removeprefix('[PASS] ') for line in lines if line.startswith('[PASS] ')]
    require(sha(raw) == build['native_output_sha256'] and len(passed) == len(set(passed)) == 11
            and set(passed) == set(build['native_required']) and
            '11 tests, 11 passed, 0 failed, 0 skipped' in lines, 'Incomplete focused native contracts')
    for key, expected in [('first_schema_fixture', 'actual_bytes_then_atomic_file_and_upload'),
                          ('accepted_schema_fixture', True)]:
        fixture = build[key]
        source = ROOT / fixture['path']
        require(sha(source.read_bytes()) == fixture['sha256'] and
                read(source)['capabilities']['uploads']['complete'] == expected, 'Schema fixture differs')
    original = read(HERE / 'baseline.json')
    require([(r['mime'], r['status']) for r in original] == [
        ('text/plain', 200), ('text/plain; charset=utf-8', 400),
        ('application/json; profile="Q4T;Release"', 400)] and
        original[0]['response']['status'] == 'pending' and
        all(r['response']['error']['param'] == 'mime_type' for r in original[1:]), 'Original failure differs')
    return build


def verify_http(record, schemas=False):
    source = (ROOT / record['source']).read_bytes()
    publication = json.loads(source)['publication']
    require(record['registered_revision'] == publication['publication_revision'] == 762 and
            record['registered_intent'] == 'STOPPED' and record['model_starts'] == 0 and
            record['native_files_processes_closed'] == 2 and len(record['protected']) == 3 and
            record['source_sha256'] == sha(source) and record['bytes'] == len(source), 'Wrong input or host state')
    require(record['durable'] == record['restored'] and
            all(r['mime_type'] == 'application/json; charset=UTF-8; profile="Q4T;Release"'
                for r in record['durable'].values()), 'File metadata differs after reopen')
    upload, file = (record['durable'][k]['id'] for k in ('upload', 'file'))
    u, f = '/v1/uploads/' + upload, '/v1/files/' + file
    sequence = [('upload','POST','/v1/uploads',200), ('part','POST',u+'/parts',200),
                ('part','POST',u+'/parts',200), ('complete','POST',u+'/complete',200),
                ('upload','POST','/v1/uploads',400), ('upload','POST','/v1/uploads',400),
                ('complete','POST',u+'/complete',200), ('retrieve','GET',f,200),
                ('download','GET',f+'/content',200), ('download','GET',f+'/content',404),
                ('delete','DELETE',f,200), ('retrieve','GET',f,404)]
    rows = record['requests']
    require(len(rows) == len(sequence) and len({r['wire']['trace'] for r in rows}) == len(rows),
            'Missing or repeated exchanges')
    for i, (r, op) in enumerate(zip(rows, sequence, strict=True)):
        wire = r['wire']
        lang, version = r['sdk'].split('-', 1)
        require((r['action'], wire['method'], wire['path'], wire['status']) == op and
                r['owner'] == ('beta' if i == 9 else 'alpha') and wire['query'] == '' and
                wire['lang'] == {'node':'js','python':'python'}[lang] and wire['version'] == version and
                r['sdk'] == ('python-2.33.0' if i in (1, 3, 7, 9, 11) else 'node-7.47.0') and
                wire['trace'] and all(re.fullmatch('[a-f0-9]{64}', wire[k]) for k in ('request_sha256','reply_sha256')),
                f'Unexpected SDK exchange {i+1}')
    data = [r['data'] for r in rows]
    body = dict(filename='issued.json', bytes=len(source), mime_type=record['declared_mime'], purpose='assistants')
    for i, request in [(0, body), (4, dict(body, mime_type='text/plain; q=one; Q=two')), (5, dict(body, purpose='vision'))]:
        require(rows[i]['wire']['request_sha256'] == request_digest(request), 'Unexpected MIME request')
    require(data[0]['id'] == upload and data[0]['status'] == 'pending' and
            all(r['upload_id'] == upload for r in data[1:3]) and data[1]['id'] != data[2]['id'], 'Wrong recorded parts')
    completion = dict(part_ids=[data[1]['id'], data[2]['id']], md5=hashlib.md5(source, usedforsecurity=False).hexdigest())
    require(all(rows[i]['wire']['request_sha256'] == request_digest(completion) for i in (3, 6)) and
            data[3] == data[6] and data[3]['id'] == upload and data[3]['status'] == 'completed' and
            data[3]['file'] == data[7] and data[7]['id'] == file and data[7]['bytes'] == len(source) and
            data[7]['filename'] == 'issued.json' and data[7]['purpose'] == 'assistants', 'Unexpected file or retry')
    require(data[8] == {'bytes':len(source),'sha256':sha(source)} and rows[8]['wire']['reply_sha256'] == sha(source)
            and data[10] == {'object':'file','id':file,'deleted':True} and
            data[4] == data[5] == {'error':'invalid_request','status':400} and
            data[9] == data[11] == {'error':'object_not_found','status':404}, 'Wrong content, isolation or deletion')
    if schemas:
        from tools.serve_responses.test_contract import errors
        for value, shape in [(body, 'upload_create'), (completion, 'upload_complete'), (data[0], 'upload_resource'),
                             (data[1], 'upload_part_resource'), (data[2], 'upload_part_resource'),
                             (data[3], 'upload_resource'), (data[6], 'upload_resource'),
                             (data[7], 'file_resource'), (data[10], 'file_deleted')]:
            require(not errors(value, shape), 'Observed value violates schema ' + shape)
    return len(rows)


def verify_release_scope(build, packages):
    scope = read(HERE / 'release-scope.json')
    chat = read(HERE.parent / 'serve-chat-mixed-history-20261212/build.json')
    shared = set(build['changed_native_sources']) | set(chat['changed_runtime_source'])
    grading = {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h', 'src/server/eval_runs.cpp'}
    require(set(scope['programs']) == set(packages) == {'primary', 'fallback'} and
            scope['protocol_sha256'] == build['embedded_protocol'] and set(scope['both_packages']) == shared
            and set(scope['fallback_only']) == grading, 'Wrong native release scope')
    for role, row in scope['programs'].items():
        require(all(row[k] == packages[role][k] for k in ('manifest', 'source_inventory', 'engine_manifest')),
                'Wrong installed sources for release comparison')
        groups = {'native': (1131, shared if role == 'primary' else shared | grading),
                  'clients': (13, {'tools/examples/js/chat_client.mjs', 'tools/serve_responses/stream_client.d.mts'}),
                  'service_tools': (170, {'tools/serve_recovery/profile_migration.py'}), 'engine_tools': (20, set())}
        for name, (count, changed) in groups.items():
            actual = row[name]['differences']
            require(row[name]['compared'] == count and set(actual) == changed, 'Wrong change set for ' + name)
            for path, identity in actual.items():
                require(identity['registered'] != identity['source'] == sha((ROOT / path).read_bytes()),
                        'Source differs from proposed scope: ' + path)
    for path in shared:
        old = [scope['programs'][role]['native']['differences'][path]['registered'] for role in packages]
        require(old[0] == old[1], 'Incompatible registered sources for shared change: ' + path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schemas', action='store_true')
    args = parser.parse_args()
    build = verify_native()
    record = read(HERE / 'thor.json')
    packages = read(HERE.parent / 'serve-video-software-codecs-20261211/packages.json')
    verify_release_scope(build, packages['programs'])
    for role, identities in build['issued_sources'].items():
        program = packages['programs'][role]
        require(identities == {k:program[k] for k in ('source_inventory', 'manifest')},
                'Wrong registered package for ' + role)
    ingress = packages['programs']['primary']['witnesses']['light']['ingress_sha256']
    require(record['host_sha256'] == build['candidate_host_sha256'] and record['ingress_sha256'] == ingress,
            'Wrong native host or registered ingress')
    print(json.dumps(dict(sdk_requests=verify_http(record, args.schemas), file_bytes=record['bytes'],
                          native_passes=len(build['native_required']), model_starts=record['model_starts'])))
