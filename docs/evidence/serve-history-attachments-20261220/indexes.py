"""One TLS scenario with isolated ownership and part-index and post-rejection controls."""
import base64
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
import time


def run(port, ca, keys, model, out, get, proc, ingress):
    stage = Path(__file__).resolve().parent
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], status='INCOMPLETE',
                  errors=[], answers={}, counts={})
    context = ssl.create_default_context(cafile=ca)
    base = '/v1/conversations'
    api = '/v1/responses'
    counter = api + '/input_tokens'
    text = 'What is the dominant color in the image? Reply with one English color word only.'
    question = dict(role='user', content=text)

    def snapshot():
        (out/'business.json').write_text(json.dumps(result, indent=2) + '\n')

    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200

    def call(name, path, payload=None, status=200, owner='alpha'):
        assert len(result['requests']) < 8
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        method, body = 'GET', None
        if payload is not None:
            method = 'POST'
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, separators=(',', ':')).encode()
            (out/(name+'.request')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1', port, timeout=45, context=context)) as client:
            start = time.monotonic()
            client.request(method, path, body, headers)
            response = client.getresponse()
            raw = response.read(1 << 20)
            elapsed = time.monotonic() - start
        assert len(raw) < (1 << 20) and not any(k.encode() in raw for k in keys.values())
        (out/(name+'.wire')).write_bytes(raw)
        record = dict(name=name, owner=owner, method=method, path=path,
                      actual=response.status, expected=status, seconds=elapsed,
                      request=hashlib.sha256(body or b'').hexdigest(), reply=hashlib.sha256(raw).hexdigest())
        result['requests'].append(record)
        if response.status != status:
            result['errors'].append([name, response.status, status])
        snapshot()
        assert response.status < 500, (name, response.status, raw[:150])
        check()
        return json.loads(raw)

    def source(color):
        data = (stage/('solid-'+color+'.png')).read_bytes()
        return 'data:image/png;base64,' + base64.b64encode(data).decode()

    def original(role, color):
        item = dict(role=role, content=[dict(type='input_text', text='Reference image: '),
                                       dict(type='input_image', detail='auto', image_url=source(color))])
        if role == 'assistant':
            item.update(phase='commentary')
        return item

    def request(row):
        return dict(model=model, input=[row, question], reasoning=dict(effort='none'))

    def count(name, body):
        tokens = call(name, counter, body).get('input_tokens')
        result['counts'][name] = tokens
        if not isinstance(tokens, int) or tokens <= 0:
            result['errors'].append([name, 'count'])
        return tokens

    def answer(name, body, expected, tokens=None):
        reply = call(name, api, dict(body, temperature=0, seed=42, max_output_tokens=48, store=False))
        value = ''.join(p['text'] for row in reply.get('output', []) if row['type'] == 'message'
                        for p in row['content'] if p['type'] == 'output_text').strip()
        actual = (reply.get('usage') or {}).get('input_tokens')
        result['answers'][name] = dict(answer=value, color=expected, prompt=actual)
        if reply.get('status') != 'completed' or not isinstance(actual, int) or actual < 1:
            result['errors'].append([name, 'incomplete'])
        if tokens is not None and tokens != actual:
            result['errors'].append([name, 'tokens', tokens, actual])
        if not re.fullmatch(expected + r'[.!]?', value, re.I):
            result['errors'].append([name, 'color', value])
        snapshot()


    row = original('assistant', 'green')
    small = row['content'][1] | dict(detail='low')
    record = call('record', base, dict(items=[row]))
    for guided in (False, True):
        body = request(dict(row, content=[small] * 9))
        if guided:
            body.update(instructions='Read carefully.', text=dict(verbosity='low'))
        for path, name in [(counter, 'limit-count'), (api, 'limit-generate')]:
            name += '-guided' if guided else '-plain'
            error = call(name, path, body, status=400).get('error') or {}
            if error.get('param') != 'input[0].content[8]':
                result['errors'].append([name, error.get('param')])
    count('eight', request(dict(row, content=[small] * 8)))
    compatible = dict(model=model, input=[question], reasoning=dict(effort='none'),
                      conversation=record['id'])
    tokens = count('count-after', compatible)
    answer('after', compatible, 'green', tokens)
    assert len(result['requests']) == 8 and not result['errors'], result['errors']
    result['status'] = 'PASS'
    snapshot()
    return result
