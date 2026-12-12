"""Cancel an actual Assistants generation after its first text delta over TLS."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
from pathlib import Path
import ssl
import sys

BASE = Path(__file__).resolve().parent.parent / 'serve-responses-audio-20261212' / 'device.py'
sys.path.insert(0, str(BASE.parent))
spec = importlib.util.spec_from_file_location('thor_private_service', BASE)
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


def business(port, ca, keys, _sdks, out):
    tls = ssl.create_default_context(cafile=ca)
    model = 'qwen3.8-flash-next'
    reports = {}
    limit = 2 << 20

    def connect():
        return HTTPSConnection('127.0.0.1', port, context=tls, timeout=90)

    def headers(owner):
        return {'Authorization': 'Bearer ' + keys[owner], 'Content-Type': 'application/json',
                'OpenAI-Beta': 'assistants=v2'}

    def keep(label, status, raw):
        assert len(reports) < 10 and label not in reports and len(raw) < limit
        assert all(key.encode() not in raw for key in keys.values())
        (out / (label + '.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
        reports[label] = dict(status=status, sha256=hashlib.sha256(raw).hexdigest())

    def call(label, method, path, body=None, owner='alpha', expected=200):
        with closing(connect()) as conn:
            conn.request(method, '/v1' + path, json.dumps(body) if body is not None else None,
                         headers(owner))
            response = conn.getresponse()
            raw = response.read(limit)
            keep(label, response.status, raw)
            assert response.status == expected, (label, response.status)
            return json.loads(raw)

    assistant = call('assistant', 'POST', '/assistants',
                     dict(model=model, temperature=0, reasoning_effort='none'))
    request = dict(assistant_id=assistant['id'], stream=True, max_completion_tokens=1024,
                   thread=dict(messages=[dict(role='user', content=
                       'Write a handover note for a colleague operating a single-GPU inference service. '
                       'Explain how to check readiness, inspect a cancelled request, read the logs '
                       'and confirm the next request works. Use four short paragraphs.')]))
    frames = []
    route = None
    cancelled = None
    with closing(connect()) as conn:
        conn.request('POST', '/v1/threads/runs', json.dumps(request), headers('alpha'))
        response = conn.getresponse()
        raw = bytearray()
        name = None
        for line in response:
            raw.extend(line)
            assert len(raw) < limit
            if line.startswith(b'event: '):
                name = line[7:].strip().decode()
            if not line.startswith(b'data: '):
                continue
            data = line[6:].strip()
            if data == b'[DONE]':
                assert name == 'done'
                continue
            item = json.loads(data)
            frames.append((name, item))
            if name == 'thread.run.created':
                thread = '/threads/' + item['thread_id']
                route = thread + '/runs/' + item['id']
            if (name == 'thread.message.delta' and cancelled is None and
                    any(p.get('text', {}).get('value') or p.get('refusal') for p in item['delta']['content'])):
                cancelled = call('cancel', 'POST', route + '/cancel')
        keep('live', response.status, bytes(raw))
        assert response.status == 200 and bytes(raw).rstrip().endswith(b'data: [DONE]')
    assert route and cancelled and cancelled['status'] == 'cancelled'
    message, = [data for name, data in frames if name == 'thread.message.incomplete']
    step, = [data for name, data in frames if name == 'thread.run.step.cancelled']
    assert [name for name, _ in frames][-3:] == [
        'thread.message.incomplete', 'thread.run.step.cancelled', 'thread.run.cancelled']
    assert message['incomplete_details'] == {'reason': 'run_cancelled'} and message['incomplete_at'] > 0
    def fragment(part):
        return part['text']['value'] if part['type'] == 'text' else part['refusal']

    text = ''.join(map(fragment, message['content']))
    streamed = ''.join(fragment(p) for name, data in frames if name == 'thread.message.delta'
                       for p in data['delta']['content'])
    assert text and streamed == text
    assert step['step_details']['message_creation']['message_id'] == message['id']
    path = thread + '/messages/' + message['id']
    assert call('message', 'GET', path) == message
    assert call('run', 'GET', route) == frames[-1][1] == cancelled
    assert call('step', 'GET', route + '/steps/' + step['id']) == step
    assert call('list', 'GET', thread + '/messages?run_id=' + cancelled['id'])['data'] == [message]
    call('foreign', 'GET', path, owner='beta', expected=404)
    follow = call('chat', 'POST', '/chat/completions', dict(
        model=model, temperature=0, reasoning_effort='none', max_tokens=64,
        messages=[dict(role='user', content='What is 17 + 25? Reply only with the number.')]))
    answer = follow['choices'][0]['message']['content'].strip()
    assert answer == '42'
    return dict(requests=reports, frames=len(frames), run=cancelled['id'], message=message['id'],
                sampled_text=text, answer=answer)


if __name__ == '__main__':
    driver.run = business
    driver.main()
