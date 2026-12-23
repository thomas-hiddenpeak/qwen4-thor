"""Check ChatKit browser tool output and read it back using a stock management SDK."""
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
from urllib.parse import parse_qsl, urlsplit


LOOKUP = 'read_release_record'
QUESTION = 'Look up the current publication revision in the project release record.'


def digest(value):
    return hashlib.sha256(value).hexdigest()


def issue_workflow(request, model):
    tool = {'type': 'function', 'name': LOOKUP, 'description': 'Read the actual q4t publication receipt.',
            'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False, 'required': []}}
    body = {'model': model, 'reasoning': {'effort': 'none'}, 'tools': [tool], 'instructions':
            'Use the project lookup for a new release question. Once the lookup returns, answer with the returned integer only.'}
    row, reply = request('POST', '/agents', body, 'owner', {'OpenAI-Beta': 'agents=v1'})
    assert row['status'] in (200, 201) and reply['id'].startswith('agent_')
    return row, reply['id']


def native_requests(cfg):
    origin = urlsplit(cfg['base'])
    assert (origin.scheme, origin.hostname, origin.path) == ('https', '127.0.0.1', '/v1')
    context = ssl.create_default_context(cafile=cfg['certificate'])

    def request(method, path, body, credential, headers=None):
        conn = http.client.HTTPSConnection(origin.hostname, origin.port, context=context, timeout=45)
        key = cfg[credential] if credential in ('owner', 'peer') else credential
        try:
            conn.request(method, origin.path + path, json.dumps(body).encode(), headers={
                'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', **(headers or {})})
            response = conn.getresponse()
            mime = response.headers['content-type'].split(';')[0]
            trace = response.headers['x-request-id']
            data = response.read(2**20 + 1)
            assert trace and len(data) <= 2**20
            record = dict(method=method, path=origin.path + path, status=response.status, mime=mime,
                          trace=trace, sha256=digest(data))
            if mime == 'text/event-stream':
                entries = data.decode().replace('\r\n', '\n').split('\n\n')
                payloads = ['\n'.join(line[5:].lstrip(' ') for line in entry.splitlines()
                                      if line.startswith('data:')) for entry in entries]
                events = [json.loads(payload) for payload in payloads if payload]
                assert events and all(event['type'] != 'error' for event in events)
                return record, events
            assert mime == 'application/json'
            return record, json.loads(data)
        finally:
            conn.close()
    return request


@contextmanager
def reader(sdk, runtime, config, errors):
    language, version = sdk.split('-', 1)
    folder = Path(__file__).parent
    args = ([runtime, '-I', '-B', folder/'chatkit_reader.py'] if language == 'python'
            else ['node', folder/'chatkit_reader.mjs', runtime])
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                          text=True, env=env) as child:
        def exchange(command):
            child.stdin.write(json.dumps(command) + '\n')
            child.stdin.flush()
            line = child.stdout.readline()
            if not line:
                raise RuntimeError(f'{sdk} exited without a reply')
            return json.loads(line)
        try:
            assert exchange(dict(config, version=version)) == {'version': version}
            yield exchange
        finally:
            child.stdin.close()
            try:
                code = child.wait(6)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise
            if code:
                raise RuntimeError(f'{sdk} exited with status {code}')


def verify_answer(events, call, result):
    replaced, = (e['item'] for e in events if e['type'] == 'thread.item.replaced')
    assert replaced['call_id'] == call['call_id'] and replaced['output'] == result
    item, = (e['item'] for e in events if e['type'] == 'thread.item.done' and e['item']['type'] == 'assistant_message')
    text = ''.join(p['text'] for p in item['content'])
    deltas = [e['update']['delta'] for e in events if e['type'] == 'thread.item.updated'
              and e['item_id'] == item['id'] and e['update']['type'] == 'assistant_message.content_part.text_delta']
    assert deltas and ''.join(deltas).strip() == text.strip() == str(result['publication_revision'])
    return item['id']


def scenario(sdk, exchange, request, contract, agent, revision):
    wires, browser = [], []

    def call(op, verb, path, *args, role='owner', missing=False, query=None, **params):
        reply = exchange(dict(role=role, op=op, args=args, params=params))
        raw = reply['wire']
        assert (raw['method'], raw['path'], raw['mime']) == (verb, '/v1' + path, 'application/json')
        assert raw['trace'] and raw['status'] == (404 if missing else 200)
        expected = query if query is not None else params if verb == 'GET' else {}
        assert sorted(parse_qsl(raw['query'], strict_parsing=True)) == sorted((k, str(v)) for k, v in expected.items())
        _, schema, validation = contract.check(raw, raw['reply'], client=sdk)
        body = raw['reply']
        stored = dict(raw, schema=schema, validation=validation, role=role)
        if 'client_secret' in body:
            assert op in ('sessions.create', 'sessions.cancel') and body['client_secret'].startswith('cksec_')
            stored['client_secret_sha256'] = digest(body['client_secret'].encode())
            stored['reply'] = {k: v for k, v in body.items() if k != 'client_secret'}
        wires.append(stored)
        if missing:
            assert reply['parsed'] is None and body['error']['code']
        else:
            assert reply['parsed'] == body, 'SDK projection differs from the HTTP response'
        return body

    def visit(token, action, params, status):
        row, reply = request('POST', '/chatkit', {'type': action, 'params': params}, token)
        assert row['status'] == status, f'{action} HTTP {row["status"]}'
        browser.append(dict(row, action=action))
        return reply

    user = 'release-' + sdk
    grant = call('sessions.create', 'POST', '/chatkit/sessions', user=user, workflow={'id': agent},
                 chatkit_configuration={'automatic_thread_titling': {'enabled': False}})
    token, session = grant['client_secret'], grant['id']
    assert grant['user'] == user and grant['workflow']['id'] == agent and grant['status'] == 'active'
    message = {'content': [{'type': 'input_text', 'text': QUESTION}], 'attachments': [],
               'inference_options': {'tool_choice': {'id': LOOKUP}}}
    opened = visit(token, 'threads.create', {'input': message}, 200)
    tid, = (e['thread']['id'] for e in opened if e['type'] == 'thread.created')
    tool, = (e['item'] for e in opened if e['type'] == 'thread.item.done' and e['item']['type'] == 'client_tool_call')
    assert tool['name'] == LOOKUP and tool['arguments'] == {} and tool['status'] == 'pending'
    output = {'publication_revision': revision}
    params = {'thread_id': tid, 'result': output}
    events = visit(token, 'threads.add_client_tool_output', params, 200)
    answer_id = verify_answer(events, tool, output)
    assert visit(token, 'threads.add_client_tool_output', params, 409)['error']['code'] == 'chatkit_no_pending_tool'
    collection = '/chatkit/threads'
    detail, revoke = f'{collection}/{tid}', f'/chatkit/sessions/{session}/cancel'
    listing = call('threads.list', 'GET', collection, user=user, limit=1)
    thread = call('threads.retrieve', 'GET', detail, tid)
    assert listing['data'] == [thread] and thread['id'] == tid and thread['user'] == user
    first = call('threads.list_items', 'GET', detail+'/items', tid, limit=2, order='asc')
    question, saved = first['data']
    assert first['has_more'] and first['first_id'] == question['id'] and first['last_id'] == saved['id']
    assert question['type'] == 'chatkit.user_message' and question['content'][0]['text'] == QUESTION
    assert (saved['type'], saved['call_id'], saved['status']) == ('chatkit.client_tool_call', tool['call_id'], 'completed')
    assert json.loads(saved['output']) == output
    tail = call('threads.next_page', 'GET', detail+'/items', query={'limit': 2, 'order': 'asc', 'after': saved['id']})
    last, = tail['data']
    assert not tail['has_more'] and tail['first_id'] == tail['last_id'] == last['id'] == answer_id
    assert last['type'] == 'chatkit.assistant_message' and last['content'][0]['text'].strip() == str(revision)
    call('threads.retrieve', 'GET', detail, tid, role='peer', missing=True)
    call('sessions.cancel', 'POST', revoke, session, role='peer', missing=True)
    cancelled = call('sessions.cancel', 'POST', revoke, session)
    assert cancelled['id'] == session and cancelled['client_secret'] == token and cancelled['status'] == 'cancelled'
    assert visit(token, 'threads.get_by_id', {'thread_id': tid}, 401)['error']['code']
    deleted = call('threads.delete', 'DELETE', detail, tid)
    assert deleted == {'id': tid, 'object': 'chatkit.thread.deleted', 'deleted': True}
    call('threads.retrieve', 'GET', detail, tid, missing=True)
    assert len(wires) == 10 and len(browser) == 4
    assert len({r['trace'] for r in [*wires, *browser]}) == len(wires) + len(browser)
    return dict(sdk=sdk, thread=tid, session=session, call_id=tool['call_id'], answer_id=answer_id,
                revision=revision, requests=wires, browser=browser)
