"""One TLS scenario with isolated ownership and ordinary packed greedy decode controls."""
import gzip
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
import time


def run(port, ca, keys, model, out, get, proc, ingress):
    stage = Path(__file__).resolve().parent
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], status='INCOMPLETE',
                  errors=[], answers={}, counts={})
    context = ssl.create_default_context(cafile=ca)
    api = '/v1/responses'
    def snapshot():
        (out/'business.json').write_text(json.dumps(result, indent=2) + '\n')

    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200

    def call(name, path, payload=None, status=200, owner='alpha'):
        assert len(result['requests']) < 4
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


    evidence = stage.parents[1]/'docs/evidence/serve-history-attachments-20261220'
    original = json.loads(gzip.decompress((evidence/'review.json.gz').read_bytes()))['device']
    previous = json.loads(gzip.decompress((evidence/'device.json.gz').read_bytes()))['verified']
    for key, prior, route, color in [('original', original, api, 'green'),
                                     ('swap-user', previous, api, 'blue'),
                                     ('chat-user', previous, '/v1/chat/completions', 'green')]:
        payload, expected = map(json.loads, prior['messages'][key])
        assert payload['model'] == model and payload['temperature'] == 0
        response = call(key, route, payload, owner='beta' if key == 'chat-user' else 'alpha')

        def extract(row):
            if key == 'chat-user':
                assert row['choices'][0]['finish_reason'] == 'stop'
                return (row['choices'][0]['message']['content'], row['usage']['prompt_tokens'],
                        row['usage']['completion_tokens'])
            assert row['status'] == 'completed'
            value = ''.join(part['text'] for item in row['output'] if item['type'] == 'message'
                            for part in item['content'] if part['type'] == 'output_text')
            return value, row['usage']['input_tokens'], row['usage']['output_tokens']

        observed = extract(response)
        result['answers'][key] = list(observed)
        snapshot()
        assert observed == extract(expected) and observed[0].strip().lower() == color
        assert observed[2] >= 2
        if key == 'original':
            saved = response
    lookup = call('read-back', api + '/' + saved['id'])
    assert lookup['id'] == saved['id'] and lookup['output'] == saved['output']
    assert not result['errors'] and len(result['requests']) == 4
    result['status'] = 'PASS'
    snapshot()
    return result
