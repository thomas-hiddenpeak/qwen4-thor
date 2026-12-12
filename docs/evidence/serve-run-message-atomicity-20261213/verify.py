"""Verify durable Run admission observations and the two rev772 patch preimages."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-citations-provider-release-20261213'
SAMPLING = HERE.parent / 'serve-run-sampling-contract-20261213'
ROUTES = {'existing', 'combined'}
CASES = {'bad_content', 'foreign_file', 'missing_file', 'unknown_model', 'valid'}


def main(schema=None):
    origin = json.loads((HERE / 'host.json').read_bytes())
    assert origin['arch'] == 'aarch64' and 'Thor' in origin['model']
    assert origin['model_starts'] == origin['device_registrations'] == 0
    assert '3 tests, 3 passed, 0 failed, 0 skipped' in (HERE / 'focused.txt').read_text()
    capture = gzip.decompress((HERE / 'requests.jsonl.gz').read_bytes())
    assert hashlib.sha256(capture).hexdigest() == origin['raw_requests_sha256']
    results = [json.loads(line) for line in capture.splitlines()]
    reads = {r['entry']: r for r in map(json.loads, (HERE / 'reopened.jsonl').read_text().splitlines())}
    assert len(results) == 10 and reads.keys() == ROUTES
    assert {(r['entry'], r['case']) for r in results} == {(e,c) for e in ROUTES for c in CASES}
    if schema:
        from jsonschema import Draft202012Validator
        raw = schema.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == json.loads((SAMPLING / 'host.json').read_bytes())['schema_sha256']
        components = json.loads(raw)['components']
    def validate(name, data, expected=True):
        if schema:
            ref = {'$ref': '#/components/schemas/' + name, 'components': components}
            assert Draft202012Validator(ref).is_valid(data) == expected, name

    errors = {}
    for row in results:
        case, entry, before, after = (row[k] for k in ('case','entry','before','after'))
        combined = entry == 'combined'
        validate('CreateThreadAndRunRequest' if combined else 'CreateRunRequest',
                 row['request'], case != 'bad_content')
        assert before.keys() == after.keys() == {'threads','stores','members','responses'}
        assert [len(before[k]) for k in ('threads','stores','members','responses')] == (
            [0,0,0,0] if combined else [1,1,0,0])
        if case != 'valid':
            assert after == before and row['calls'] == 0
            error = row['reply']['error']
            if case == 'bad_content':
                assert row['status'] == 400
                field = 'thread.messages' if combined else 'additional_messages'
                assert error['param'] == field + '[1].content'
            else:
                assert row['status'] == 404
                code = 'model_not_found' if case == 'unknown_model' else 'object_not_found'
                assert error['code'] == code
            errors[entry,case] = row['reply']
            continue
        assert row['status'] == 200 and row['calls'] == 1
        assert all(len(v) == 1 for v in after.values())
        read = reads[entry]
        messages = read['messages']['data']
        assert [m['content'][0]['text']['value'] for m in messages] == (
            ([] if combined else ['original']) + ['first','second','actual worker output'])
        assert [m['role'] for m in messages] == ['user'] * (len(messages)-1) + ['assistant']
        thread_id = read['thread']['id']
        assert all(m['thread_id'] == thread_id for m in messages)
        assert messages[-1]['run_id'] == row['reply']['id'] == read['run_id']
        thread = after['threads'][0]
        assert thread['id'] == thread_id and len(thread['data']['runs']) == 1
        assert thread['data']['runs'][0]['response_ids'] == [after['responses'][0]['id']]
        assert after['responses'][0]['data']['response']['status'] == 'completed'
        resources = read['thread']['tool_resources']
        file_id = messages[-3]['attachments'][0]['file_id']
        assert resources['code_interpreter']['file_ids'] == [file_id]
        assert read['member']['id'] == file_id and read['member']['status'] == 'in_progress'
        assert resources['file_search']['vector_store_ids'] == [read['member']['vector_store_id']]
        assert resources['file_search']['vector_store_ids'] == [after['stores'][0]['id']]
        if not combined:
            assert before['stores'][0]['id'] == after['stores'][0]['id']
            assert before['threads'][0]['id'] == thread_id
        validate('RunObject', row['reply'])
        validate('ThreadObject', read['thread'])
        for message in messages:
            validate('MessageObject', message)
    provider = HERE.parent / 'serve-public-project-provider-20261213'
    previous_wire = json.loads(gzip.decompress((provider / 'http.json.gz').read_bytes()))
    previous_error = json.loads(previous_wire['foreign-response'])
    previous_status = next(x['http'] for x in json.loads((provider / 'result.json').read_bytes())
                           ['business']['requests'] if x['name'] == 'foreign-response')
    sdk_results = json.loads((provider / 'clients.json').read_bytes())
    assert len(sdk_results) == 6 and previous_status == 404
    for client in sdk_results.values():
        original, = [x for x in client['errors'] if x['case'] == 'foreign-response']
        assert (original['status'], original['code'], original['exception']) == (
            404, previous_error['error']['code'], 'NotFoundError')
    for route in ROUTES:
        assert errors[route,'foreign_file'] == errors[route,'missing_file'] == previous_error

    receipt = json.loads((HERE / 'next-release-inputs.json').read_bytes())
    original = json.loads((SAMPLING / 'host.json').read_bytes())
    issued = json.loads((PRIOR / 'issued.json').read_bytes())['publication']
    assert receipt['issued_revision'] == issued['publication_revision'] == 772
    assert receipt['new_packages_built'] == receipt['device_registrations'] == 0
    assert receipt['roles'].keys() == {'primary', 'fallback'}
    sources = set()
    for role, item in receipt['roles'].items():
        src = json.loads((PRIOR / f'{role}-material.json').read_bytes())
        assert item['manifest'] == issued[role] and item['source'] == src['source']
        assert item['binary'] == src['engine'] and item['registered_inputs'] == 1148
        assert item['files'] == original['input_sources']
        assert all(v['before'] != v['after'] for v in item['files'].values())
        assert item['verified_dependencies'].keys() == {
            'src/server/sampling.cpp', 'include/q4t/server/sampling.h', 'src/server/assistant_run_admission.cpp'}
        sources.add(item['source'])
    assert len(sources) == 2
    print('Eight failures retained their complete object snapshots; two accepted Runs reopened with scoped attachments. Both registered source preimages matched.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema', type=Path)
    main(parser.parse_args().schema)
