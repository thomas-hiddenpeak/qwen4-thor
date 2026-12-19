"""One TLS scenario with isolated ownership and owner and projected path controls."""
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

    def snapshot():
        (out/'business.json').write_text(json.dumps(result, indent=2) + '\n')

    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200

    def call(name, path, payload=None, status=200, owner='alpha', delete=False):
        assert len(result['requests']) < 20
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        method, body = ('DELETE' if delete else 'GET'), None
        if payload is not None:
            method = 'POST'
            if isinstance(payload, bytes):
                headers['Content-Type'] = 'multipart/form-data; boundary=fixture'
                body = payload
            else:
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

    def upload(name, filename, content):
        prefix = ('--fixture\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                  '--fixture\r\nContent-Disposition: form-data; name="file"; filename="' +
                  filename + '"\r\nContent-Type: application/octet-stream\r\n\r\n')
        raw = prefix.encode() + content + b'\r\n--fixture--\r\n'
        reply = call(name, '/v1/files', raw)
        assert reply['filename'] == filename and reply['bytes'] == len(content)
        return reply['id']

    number = 'What is the approval number in the attached text file? Reply with the number only.'
    color = 'What is the dominant color in the attached image? Reply with one English color word only.'

    def request(row, prompt=number, **fields):
        data = ([] if row is None else [row]) + [dict(role='user', content=prompt)]
        return dict(model=model, input=data, reasoning=dict(effort='none'), **fields)

    def count(name, body):
        tokens = call(name, counter, body).get('input_tokens')
        result['counts'][name] = tokens
        if not isinstance(tokens, int) or tokens <= 0:
            result['errors'].append([name, 'count'])
        return tokens

    def answer(name, body, expected, tokens, store=False):
        reply = call(name, api, dict(body, temperature=0, seed=42, max_output_tokens=32, store=store))
        value = ''.join(p['text'] for row in reply.get('output', []) if row['type'] == 'message'
                        for p in row['content'] if p['type'] == 'output_text').strip()
        actual = (reply.get('usage') or {}).get('input_tokens')
        result['answers'][name] = dict(answer=value, expected=expected, prompt=actual)
        if reply.get('status') != 'completed' or not isinstance(actual, int) or actual != tokens:
            result['errors'].append([name, 'usage', tokens, actual])
        if not re.fullmatch(expected + r'[.!]?', value, re.I):
            result['errors'].append([name, 'answer', value])
        snapshot()
        return reply.get('id')

    doc = upload('text', 'note.txt', b'Project restart verification. The approval number is 794.\n')
    png = upload('image', 'color.png', (stage/'solid-green.png').read_bytes())
    cid = call('create', base, {})['id']
    raw = dict(role='assistant', phase='commentary', content=[
        dict(type='input_text', text='Reference attachments.'),
        dict(type='input_file', file_id=doc), dict(type='input_image', file_id=png, detail='low')])
    body = request(raw, conversation=cid)
    first = count('fresh-count', body)
    answer('fresh', body, '794', first, True)
    item = call('items', base + '/' + cid + '/items?order=asc')['data'][0]
    assert item == dict(raw, id=item['id'], type='message', status='completed')
    ref = dict(type='item_reference', id=item['id'])
    call('other-item', counter, request(item), 404, 'beta')
    call('other-ref', counter, request(ref), 404, 'beta')
    for name, fid in [('text', doc), ('image', png)]:
        reply = call('erase-' + name, '/v1/files/' + fid, delete=True)
        assert reply['id'] == fid and reply['deleted']
    for i, name in enumerate(['new-text', 'new-image'], 1):
        reply = call(name, counter, request(dict(raw, content=[raw['content'][i]])), 404)
        if reply['error'].get('param') != 'input[0].content[0].file_id':
            result['errors'].append([name, 'field', reply['error'].get('param')])
    drop = dict(item, content=item['content'][:1])
    call('drop', api, dict(request(drop), store=False, max_output_tokens=16), 409)
    for name, row, prompt, expected, extra in [
            ('full', item, number, '794', {}),
            ('reference', ref, color, 'green', {}),
            ('continued', None, color, 'green', dict(conversation=cid))]:
        body = request(row, prompt, **extra)
        n = count(name + '-count', body)
        if name == 'full' and n != first:
            result['errors'].append([name, 'drift', first, n])
        answer(name, body, expected, n)
    snapshot()
    assert len(result['requests']) == 19 and not result['errors'], result['errors']
    result['status'] = 'PASS'
    snapshot()
    return result
