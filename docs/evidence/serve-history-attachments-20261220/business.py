"""One TLS scenario with isolated ownership and four paired image-answer controls."""
import base64
from contextlib import closing
from copy import deepcopy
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
        assert len(result['requests']) < 32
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

    roles = ['system', 'developer', 'assistant', 'user']
    colors = ['blue', 'green'] * 2
    rows = [original(r, c) for r, c in zip(roles, colors)]
    path = base + '/' + call('create', base, {})['id'] + '/items'
    masked = call('append', path, dict(items=rows))['data']
    visible_url = path + '?order=asc&include%5B%5D=message.input_image.image_url'
    visible = call('full', visible_url)['data']
    assert len(visible) == len(masked) == 4
    for public, stored, source_item in zip(masked, visible, rows):
        assert stored == dict(source_item, id=stored['id'], type='message', status='completed')
        scrubbed = deepcopy(stored)
        scrubbed['content'][1]['image_url'] = None
        assert public == scrubbed
    refs = [dict(type='item_reference', id=m['id']) for m in visible]
    call('other-page', visible_url, status=404, owner='beta')
    call('other-ref', counter, request(refs[2]), 404, 'beta')
    call('masked-replay', counter, request(masked[2]), 400)
    changed = deepcopy(visible[2])
    changed['content'][1]['image_url'] = source('green')
    call('changed', counter, request(changed), 409)
    for role in roles[:3]:
        message = dict(role=role, content=[dict(type='image_url', image_url=dict(url=source('blue')))])
        call('chat-'+role, '/v1/chat/completions', dict(model=model, messages=[message, question],
                                                      max_tokens=32), 400)
    for i, (role, color) in enumerate(zip(roles, colors)):
        params = request(refs[i])
        reported = count('count-ref-'+role, params)
        if reported != count('count-full-'+role, request(visible[i])):
            result['errors'].append([role, 'projection count'])
        answer('ref-'+role, params, color, reported)
        other = colors[i ^ 1]
        answer('swap-'+role, request(original(role, other)), other)
    single = call('attach', base, dict(items=[refs[2]]))
    body = dict(model=model, input=[question], conversation=single['id'], reasoning=dict(effort='none'))
    tokens = count('count-conversation', body)
    if tokens != result['counts']['count-ref-assistant']:
        result['errors'].append(['conversation count'])
    answer('conversation', body, colors[2], tokens)
    answer('page', request(visible[2]), colors[2], tokens)
    chat = call('chat-user', '/v1/chat/completions', dict(model=model, messages=[
        dict(role='user', content=[dict(type='image_url', image_url=dict(url=source('green'))),
                                   dict(type='text', text=text)])],
        temperature=0, seed=42, max_tokens=48, chat_template_kwargs=dict(enable_thinking=False)), owner='beta')
    value = chat['choices'][0]['message']['content'].strip()
    result['answers']['chat-user'] = dict(answer=value, color='green', prompt=chat['usage']['prompt_tokens'])
    if not re.fullmatch(r'green[.!]?', value, re.I) or chat['choices'][0]['finish_reason'] != 'stop':
        result['errors'].append(['chat-user', value])
    snapshot()
    assert len(result['requests']) == 31 and not result['errors'], result['errors']
    result['status'] = 'PASS'
    snapshot()
    return result
