"""Run the official SDK on the public HTTP endpoint and verify the original wire."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUANCE = HERE.parent / 'serve-citations-provider-release-20261213/issued.json'
CLIENTS = HERE.parent / 'serve-assistant-client-readers-20261213/package-inputs.json'
READER = 'tools/serve_responses/stream_client.mjs'
SCENARIO = HERE / 'reader.mjs'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_stream(wire):
    frames = []
    for block in wire.replace('\r\n', '\n').strip().split('\n\n'):
        lines = [line for line in block.splitlines() if not line.startswith(':')]
        if not lines:
            continue
        name, payload = lines
        assert name.startswith('event: ') and payload.startswith('data: ')
        frames.append((name[7:], payload[6:]))
    assert frames.pop() == ('done', '[DONE]')
    return [(kind, json.loads(data)) for kind, data in frames]


def check_http(wire, sdk):
    rows = {r['name']: r for r in sdk['endpoint_receipts']}
    errors = {'bad_temperature': 'temperature', 'bad_top_p': 'top_p', 'bad_thread': 'body'}
    assert (set(rows) == set(wire) == {'assistant', 'check_assistant', 'stream', 'cancel', 'message',
            'run', 'step', 'messages', 'foreign', 'chat', *errors})
    assert len(rows) == len(sdk['endpoint_receipts']) == sdk['requests'] == 13
    for name, row in rows.items():
        assert row['sha256'] == sha(wire[name].encode())
        assert row['http_status'] == (400 if name in errors else 404 if name == 'foreign' else 200)
    for name, param in errors.items():
        assert json.loads(wire[name])['error']['param'] == param
    assert rows['bad_thread']['request'] == 'null'
    assert '2.00000000000000000001' in rows['bad_temperature']['request']
    assert '1.00000000000000000001' in rows['bad_top_p']['request']
    bot = json.loads(wire['assistant'])
    assert bot == json.loads(wire['check_assistant']) and bot['id'] == sdk['assistant']
    assert (bot['temperature'], bot['top_p']) == (0, 0.75)
    request = json.loads(rows['stream']['request'])
    assert request['stream'] and request['assistant_id'] == bot['id']
    assert 'temperature' not in request and 'top_p' not in request
    frames = parse_stream(wire['stream'])
    names = [kind for kind, _ in frames]
    end = ['thread.message.incomplete', 'thread.run.step.cancelled', 'thread.run.cancelled']
    assert names[-3:] == end and all(names.count(kind) == 1 for kind in end)
    assert len(frames) == sdk['events'] and sdk['final_event'] == end[-1]
    msg, step, run = [data for _, data in frames[-3:]]
    assert msg == json.loads(wire['message']) and [msg] == json.loads(wire['messages'])['data']
    assert run == json.loads(wire['run']) == json.loads(wire['cancel'])
    assert step == json.loads(wire['step']) and step['status'] == 'cancelled'
    assert run['status'] == 'cancelled' and (run['temperature'], run['top_p']) == (0, 0.75)
    assert run['id'] == msg['run_id'] == step['run_id'] == sdk['id']
    assert run['thread_id'] == msg['thread_id'] == step['thread_id'] == sdk['thread']
    assert run['assistant_id'] == bot['id'] and step['id'] == sdk['step']
    assert msg['id'] == step['step_details']['message_creation']['message_id'] == sdk['message']
    assert msg['status'] == 'incomplete' and msg['incomplete_at'] > 0
    assert msg['incomplete_details'] == {'reason': sdk['reason']} == {'reason': 'run_cancelled'}
    def content(part):
        assert part['type'] in ('text', 'refusal')
        return part['text']['value'] if part['type'] == 'text' else part['refusal']
    text = ''.join(content(p) for p in msg['content'])
    streamed = ''.join(content(p) for kind, data in frames if kind == 'thread.message.delta'
                       for p in data['delta']['content'])
    assert text and text == streamed and sha(text.encode()) == sdk['partial_sha256']
    assert msg['content'][0]['type'] == sdk['partial_type']
    assert json.loads(wire['foreign'])['error']['code'] == 'object_not_found' and sdk['foreign_status'] == 404
    assert json.loads(wire['chat'])['choices'][0]['message']['content'].strip() == sdk['answer'] == '42'
    assert sdk['stored_matches'] and sdk['model_requests'] == 2 and sdk['invalid_requests'] == 3


def run(port, certificate, keys, model, capacity, output, *, role, distribution):
    sdk_plan = json.loads((ROOT / 'build/stored-tool-wire/sdk-plan.json').read_bytes())
    version = {'primary': '6.34.0', 'fallback': '7.47.0'}[role]
    pin = json.loads(CLIENTS.read_bytes())['roles'][role]['readers'][READER]['candidate']
    script = Path(distribution) / READER
    assert sha(script.read_bytes()) == pin
    issued = json.loads(ISSUANCE.read_bytes())['publication']
    args = dict(base=('https' if certificate else 'http') + f'://127.0.0.1:{port}/v1',
        sdk=sdk_plan['sdks']['node-' + version], keys=keys, reader=str(script), reader_sha256=pin,
        source_sha256=sha(ISSUANCE.read_bytes()), revision=issued['publication_revision'],
        model=model, capacity=capacity, output=str(output))
    env = dict(os.environ, NO_PROXY='127.0.0.1')
    if certificate:
        env['NODE_EXTRA_CA_CERTS'] = str(certificate)
    raw = subprocess.check_output([sdk_plan['node'], SCENARIO], input=json.dumps(args).encode(),
                                  env=env, timeout=160)
    actual = json.loads(raw)
    assert actual['revision'] == 772 and actual['official_node'] == version and actual['reader_sha256'] == pin
    check_http(json.loads(gzip.decompress((output / 'http.json.gz').read_bytes())), actual)
    return actual
