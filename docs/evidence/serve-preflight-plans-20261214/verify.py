"""Replay Thor preflight replies, disjoint response schemas and a previous writer."""
import argparse
from email.message import Message
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools/examples')]
import chat_client as chat
from tools.project_tasks import migration, migration_fixtures, store


def read(path):
    return json.loads(path.read_bytes())


def archive(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def responses():
    single, double, bad_file = archive(HERE / 'audio-http.json.gz')
    pdf, missing, final = archive(HERE / 'combined-http.json.gz')
    rows = (single, double, bad_file, pdf, missing, final)
    assert [r['status'] for r in rows] == [200, 200, 400, 200, 404, 200]
    for row in rows:
        assert sha(chat.dump_json(row['request']).encode()) == row['request_sha256']
        assert sha(row['response'].encode()) == row['response_sha256']
    assert json.loads(bad_file['response'])['error']['param'] == 'messages[0].content[0]'
    assert json.loads(missing['response'])['error']['param'] == 'model'
    answer = chat.read_json(io.BytesIO(final['response'].encode()))
    assert answer.model == 'project/voice' and answer.message['content'] == '交易'
    assert answer.usage['prompt_tokens_details']['audio_tokens'] == 55
    old = archive(HERE.parent / 'serve-chat-audio-cache-20261214/http.json.gz')['preflight']
    return old, single, double, pdf


def schema_cases(plans):
    from jsonschema import Draft202012Validator as Validator
    from tools.serve_preflight import check_schema
    forms = check_schema.validators()
    bundled = read(ROOT / 'docs/serve-openapi-bundle-v1.json')
    ref = bundled['paths']['/v1/chat/preflight']['post']['responses']['200']['content']['application/json']['schema']
    validators = [forms['preflight'], Validator(dict(components=bundled['components'], **ref))]
    old, single, double, pdf = [json.loads(row['response']) for row in plans]
    historical_pdf = read(HERE.parent / 'serve-file-integration-business-20261110/pdf-preflight.wire')
    for value in (old, single, double, pdf, historical_pdf):
        assert check_schema.check_value(value, forms) == 'preflight'
        for validator in validators:
            validator.validate(value)
    def replace(base, section, **changes):
        return dict(base, **{section: dict(base[section], **changes)})
    wrong = [
        dict(old, prompt='premature'), dict(old, token_ids=[]), dict(old, prompt_tokens=12288),
        dict(old, execution_guaranteed=True), dict(old, requested_model='alias'), dict(old, model='without digest'),
        replace(single, 'input', tokens=1), replace(single, 'input', capacity=False),
        replace(single, 'audio', transcribed=True), replace(double, 'audio', parts=0),
        replace(single, 'checks', gpu_executed=True), replace(double, 'checks', tokenizer=True),
        replace(double, 'output', preparation_tokens=0), replace(pdf, 'moderation', scores_executed=True),
        replace(pdf, 'file_preparation', snapshots_persisted=True), replace(pdf, 'file_preparation', model_steps=1),
    ]
    for value in wrong:
        assert not any(v.is_valid(value) for v in validators)
    client = chat.ChatClient('http://localhost/v1')
    class Response(io.BytesIO):
        status = 200
        headers = Message()
        headers['Content-Type'] = 'application/json'
    pin = read(HERE / 'native-build.json')['protocol']
    for index, row in enumerate(plans):
        body = row['request']
        def replay(pin):
            with patch.object(client, '_post', return_value=Response(row['response'].encode())) as post:
                try:
                    return client.preflight(body['request'], include_prompt=body.get('include_prompt', False),
                                            include_token_ids=body.get('include_token_ids', False), protocol_sha256=pin)
                finally:
                    assert post.call_count == 1
        result = replay(pin if index else None)
        assert result == json.loads(row['response'])
        if index == 0:
            try: replay(pin)
            except chat.ProtocolError: pass
            else: raise AssertionError('unsigned historical response satisfied a protocol pin')
    return dict(valid_per_schema=5, invalid_per_schema=len(wrong), registers_request=False,
                historical_pdf_bytes=historical_pdf['file_preparation']['source_bytes'])


def results(plans):
    build = read(HERE / 'native-build.json')
    for key, hashes in build['changed_inputs'].items():
        assert sha((ROOT / key).read_bytes()) == hashes[1]
    assert f"{build['tests']} tests, {build['tests']} passed, 0 failed" in (HERE / 'native-tests.txt').read_text()
    first, last = [read(HERE / (name + '-device.json')) for name in ('audio', 'combined')]
    assert [first['status'], last['status']] == ['INCOMPLETE', 'PASS'] and last['posted'] == first['posted'] == 3
    assert all(v['starts'] == 1 and v['model_exit'] == 0 and v['registered_ledger_unchanged'] and
               v['candidate'] == build['candidate'] and v['protocol'] == build['protocol'] for v in (first, last))
    assert sha((HERE / 'audio-http.json.gz').read_bytes()) == last['reused_audio_wire_sha256']
    observed = [json.loads(row['response']) for row in plans[1:]]
    a, b, exact = observed
    assert all(v['protocol_source_sha256'] == build['protocol'] for v in observed)
    assert 'requested_model' not in a and [b['requested_model'], exact['requested_model']] == ['project/voice'] * 2
    assert [v['input'] for v in (a,b)] == last['audio_bounds'] == [
        dict(tokens=None,mode='context_upper_bound',capacity=n) for n in (12288,16384)]
    assert [v['audio']['parts'] for v in (a,b)] == [1,2]
    assert exact['file_preparation']['source_bytes'] == 631 and 'Embedded actual PDF 42' in exact['prompt']
    assert len(exact['token_ids']) == exact['prompt_tokens'] == last['exact_prompt_tokens'] == 1495
    guards = [read(HERE / (n+'-lease.json')) for n in ('guard','audio','combined')]
    assert [g['child_returncode'] for g in guards] == [1,1,0]
    assert all(g['nvml_session']['status']=='OK' and g['nvml_session']['worker_reaped'] for g in guards[1:])
    assert [v['outcome'] for v in read(HERE / 'runs.json')] == [g['status'] for g in guards]
    sdk = read(HERE / 'sdks.json')
    assert {r['sdk'] for r in sdk} == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert all(r['results'] == [[200,'q4t.preflight']]*3 + [[400,'invalid_request'],[200,'q4t.chat.preflight'],
                         [404,'model_not_found'],[200,'交易']] for r in sdk)
    package = read(HERE.parent / 'serve-observer-mov-release-20261213/registration/packages.json')
    packaged = read(HERE / 'installed.json')
    for role in ('primary', 'fallback'):
        assert packaged[role]['manifest'] == package[role]['manifest_sha256']
        assert packaged[role]['native_audio'] == build['changed_inputs']['src/server/chat_audio_inputs.cpp'][0]
        assert packaged[role]['readback'] == {'audio_schema': False, 'pdf_schema': False}


def upgrade():
    driver = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    spec = importlib.util.spec_from_file_location('task_writer_tests', driver)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    releases = read(ROOT / migration.REGISTRY)['releases']
    name = str((HERE / 'source-history.tar.gz').relative_to(ROOT))
    index, = (i for i,row in enumerate(releases) if row['evidence'] == name)
    row = releases[index]
    build = ROOT / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as directory:
        source = Path(directory) / row['release']
        migration_fixtures.extract_runtime(index, source)
        old = json.loads(subprocess.check_output([sys.executable,'-IB',driver,'--old-writer',source]))
        assert old['runtime'] == row['runtime_sources']
        return dict(commit=row['source_commit'], sources_sha256=store.digest(old['runtime']),
                    **helpers.verify_anchor(source, old))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-results', action='store_true')
    args = parser.parse_args()
    plans = responses()
    results(plans)
    output = dict(schemas=schema_cases(plans), upgrade=upgrade())
    if args.write_results:
        (HERE / 'verification.json').write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n')
    else:
        assert output == read(HERE / 'verification.json')
    print('PASS: recorded bounds, PDF and moderation, six SDKs, previous task writer and snapshot')
