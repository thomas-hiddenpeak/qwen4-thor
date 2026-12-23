"""Exercise project document attachment, filtered search and deletion using a stock SDK."""
from contextlib import contextmanager
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time


@contextmanager
def reader(sdk, runtime, config, log):
    language, version = sdk.split('-', 1)
    script = Path(__file__).with_name('vector_file_reader.py')
    argv = [runtime, '-I', '-B', script] if language == 'python' else [
        'node', script.with_suffix('.mjs'), runtime]
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env, text=True)

    def send(message):
        child.stdin.write(json.dumps(message) + '\n')
        child.stdin.flush()
        result = child.stdout.readline()
        if not result:
            raise RuntimeError(f'{sdk} ended before replying')
        return json.loads(result)

    try:
        mode = 'per-method' if config.get('family') == 'artifacts' else 'resource'
        assert send(dict(config, version=version)) == dict(version=version, mode=mode)
        yield send
    finally:
        child.stdin.close()
        try:
            code = child.wait(6)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        finally:
            child.stdout.close()
        if code:
            raise RuntimeError(f'{sdk} exited with {code}')


def scenario(sdk, exchange, document, contract, generate=False, baseline=False):
    revision = json.loads(document)['publication_revision']
    name = f'q4t-release-{revision}.txt'
    digest = dict(bytes=len(document), sha256=hashlib.sha256(document).hexdigest())
    rows = []
    traces = set()
    long_value = 'x' * 513
    query = 'What publication revision was registered for this release?'

    def call(resource, op, verb, path, args=(), params=None, *, expected=200, role='owner'):
        assert len(rows) < 50
        command = dict(resource=resource, op=op, role=role, args=list(args), params=params or {}, expected=expected)
        result = exchange(command)
        row, parsed = result['wire'], result['parsed']
        assert (row['method'], row['path'], row['status'], row['role'], row['query']) == (
            verb, '/v1' + path, expected, role, ''), (op, row)
        assert row['trace'] and row['trace'] not in traces
        traces.add(row['trace'])
        body = row['reply']
        if row['mime'] == 'application/json':
            schema = contract.check(row, body, client=sdk)
            if expected >= 400:
                assert parsed is None and body['error'].get('message')
            else:
                projected = {key: parsed[key] for key in body}
                assert projected == body, (sdk, op, body, parsed)
        else:
            assert resource == 'file' and op == 'content' and body == parsed == digest
            schema = (*contract.catalog.match(row, client=sdk), 'binary')
        if verb == 'POST':
            if 'document' in command['params']:
                assert row['request_type'] == 'multipart/form-data'
            else:
                submitted = {k: v for k, v in command['params'].items() if k != 'vector_store_id'}
                assert row['body'] == submitted, (op, submitted, row['body'])
        rows.append(dict(**row, schema=list(schema)))
        return body

    store = call('store', 'create', 'POST', '/vector_stores', params=dict(name=name))['id']
    route = '/vector_stores/' + store
    uploaded = call('file', 'create', 'POST', '/files',
        params=dict(purpose='assistants', document=dict(name=name, base64=base64.b64encode(document).decode())))
    file_id = uploaded['id']
    assert uploaded['filename'] == name and uploaded['bytes'] == len(document)
    members = route + '/files'
    member = members + '/' + file_id
    file = '/files/' + file_id
    parent = dict(vector_store_id=store)
    original = {'': '发行', 'revision': revision, 'tag': 'draft'}
    updated = dict(original, tag='brief')
    none = dict(type='or', filters=[])
    tautology = dict(type='and', filters=[])
    if baseline:
        call('member', 'create', 'POST', members, [store], dict(file_id=file_id, attributes=original), expected=400)
        for filt in (none, dict(type='eq', key='k' * 65, value='x'), dict(type='eq', key='tag', value=long_value)):
            call('store', 'search', 'POST', route+'/search', [store], dict(query=query, filters=filt), expected=400)
    else:
        attached = call('member', 'create', 'POST', members, [store], dict(file_id=file_id, attributes=original))
        assert (attached['id'], attached['vector_store_id'], attached['attributes']) == (file_id, store, original)
        call('member', 'create', 'POST', members, [store], dict(file_id=file_id, attributes=original), expected=409)
        call('member', 'retrieve', 'GET', member, [file_id], parent, role='peer', expected=404)
        for _ in range(18):
            record = call('member', 'retrieve', 'GET', member, [file_id], parent)
            assert record['id'] == file_id and record['attributes'] == original
            if record['status'] == 'completed':
                break
            assert record['status'] == 'in_progress'
            time.sleep(0.5)
        else:
            raise TimeoutError('vector file did not finish ingestion')
        chunks = call('member', 'content', 'GET', member+'/content', [file_id], parent)['data']
        assert len(chunks) == 1 and json.loads(chunks[0]['text']) == json.loads(document)
        replacement = call('member', 'update', 'POST', member, [file_id], dict(parent, attributes=updated))
        assert replacement['attributes'] == updated
        compound = dict(type='and', filters=[tautology, dict(type='eq', key='', value='发行'),
            dict(type='eq', key='revision', value=revision), dict(type='in', key='tag', value=[long_value, 'brief'])])
        cases = [(tautology, True), (none, False), (compound, True),
                 (dict(type='eq', key='k' * 65, value='发行'), False),
                 (dict(type='eq', key='tag', value=long_value), False)]
        for filt, matches in cases:
            found = call('store', 'search', 'POST', route+'/search', [store],
                         dict(query=query, max_num_results=1, filters=filt))['data']
            assert [entry['file_id'] for entry in found] == ([file_id] if matches else [])
            for hit in found:
                assert hit['filename'] == name and hit['attributes'] == updated
                assert len(hit['content']) == 1 and json.loads(hit['content'][0]['text']) == json.loads(document)
        if generate:
            answer = call('response', 'create', 'POST', '/responses', params=dict(model='qwen3.8-flash-next',
                temperature=0, reasoning={'effort': 'none'}, max_output_tokens=256, max_tool_calls=1,
                parallel_tool_calls=False, tools=[dict(type='file_search', vector_store_ids=[store],
                    max_num_results=1, filters=compound)], tool_choice={'type': 'file_search'},
                include=['file_search_call.results'],
                instructions='Search the release document once. Answer with the integer value of publication_revision.',
                input=query))
            tools = [item for item in answer['output'] if item['type'] == 'file_search_call']
            assert answer['status'] == 'completed' and len(tools) == 1 and tools[0]['status'] == 'completed'
            assert [hit['file_id'] for hit in tools[0]['results']] == [file_id]
            text = ' '.join(part['text'] for item in answer['output'] if item['type'] == 'message'
                            for part in item['content'] if part['type'] == 'output_text')
            assert set(re.findall(r'(?<![a-zA-Z0-9_])\d+(?![a-zA-Z0-9_])', text)) == {str(revision)}, text
        deleted = call('member', 'delete', 'DELETE', member, [file_id], parent)
        assert deleted == dict(id=file_id, object='vector_store.file.deleted', deleted=True)
        call('member', 'retrieve', 'GET', member, [file_id], parent, expected=404)
    assert call('file', 'content', 'GET', file+'/content', [file_id]) == digest
    assert call('file', 'delete', 'DELETE', file, [file_id])['deleted']
    assert call('store', 'delete', 'DELETE', route, [store])['deleted']
    return dict(sdk=sdk, mode='resource', store=store, file_id=file_id, source=digest,
                revision=revision, hosted=generate, baseline=baseline, requests=rows)
