"""One TLS scenario with isolated ownership and owner and projected path controls."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import base64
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
        assert len(result['requests']) < 21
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

    root = stage.parents[1]
    files = root/'tests/fixtures/file_video'
    forward = upload('mp4', 'clip.mp4', (files/'transition.mp4').read_bytes())
    reverse = upload('webm', 'clip.webm', (files/'blue-red.webm').read_bytes())
    question = ('Inspect the actual video. What is the dominant color at its start '
                'and at its end? Return lowercase English colors in start and end.')
    choices = ['red', 'green', 'blue', 'yellow', 'cyan', 'magenta', 'black', 'white']
    schema = dict(type='object', additionalProperties=False, required=['start', 'end'],
                  properties={key: dict(type='string', enum=choices) for key in ('start', 'end')})
    text = dict(format=dict(type='json_schema', name='video_colors', strict=True, schema=schema))

    def clip(role, fid):
        msg = dict(role=role, content=[dict(type='input_text', text='Video for review.'),
                                      dict(type='input_file', file_id=fid)])
        if role == 'assistant':
            msg['phase'] = 'commentary'
        return msg

    def request(row, **kwargs):
        messages = ([] if row is None else [row]) + [dict(role='user', content=question)]
        return dict(model=model, reasoning=dict(effort='none'), text=text, input=messages, **kwargs)

    def check_answer(name, body, first, last):
        counted = call(name+'-count', counter, body)
        tokens = counted.get('input_tokens')
        result['counts'][name] = tokens
        response = call(name, api, dict(body, temperature=0, seed=42, max_output_tokens=128, store=False))
        raw = ''.join(p['text'] for row in response.get('output', []) if row['type'] == 'message'
                      for p in row['content'] if p['type'] == 'output_text')
        actual = (response.get('usage') or {}).get('input_tokens')
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        result['answers'][name] = dict(answer=value, prompt=actual)
        if response.get('status') != 'completed' or not tokens or tokens != actual:
            result['errors'].append([name, 'status or count', tokens, actual])
        if value != dict(start=first, end=last):
            result['errors'].append([name, 'content', value])
        snapshot()

    raw = clip('assistant', forward)
    cid = call('create', base, dict(items=[raw]))['id']
    item, = call('page', base+'/'+cid+'/items?order=asc')['data']
    assert item == dict(raw, type='message', id=item['id'], status='completed')
    ref = dict(type='item_reference', id=item['id'])
    check_answer('full', request(item), 'red', 'blue')
    check_answer('system', request(clip('system', reverse)), 'blue', 'red')
    check_answer('developer', request(clip('developer', forward)), 'red', 'blue')
    check_answer('user', request(clip('user', reverse)), 'blue', 'red')
    call('foreign', counter, request(ref), 404, 'beta')
    changed = dict(item, content=clip('assistant', reverse)['content'])
    call('changed', api, dict(request(changed), store=False, max_output_tokens=128), 409)
    url = 'data:image/png;base64,' + base64.b64encode((stage/'solid-green.png').read_bytes()).decode()
    invalid = dict(type='input_video_frames', video_frames=[url, url], video_timestamps=[0, 1])
    call('forged', counter, request(dict(raw, content=[invalid])), 400)
    over = dict(raw, content=[raw['content'][1]] + [dict(type='input_image', detail='low', image_url=url)]*8)
    error = call('over', counter, request(over), 400)
    if error['error'].get('param') != 'input[0].content[8]':
        result['errors'].append(['over', 'field', error['error'].get('param')])
    check_answer('reference', request(ref), 'red', 'blue')
    check_answer('continued', request(None, conversation=cid), 'red', 'blue')
    if len({result['counts'][name] for name in ('full', 'reference', 'continued')}) != 1:
        result['errors'].append(['history', 'count drift'])
    snapshot()
    assert len(result['requests']) == 20 and not result['errors'], result['errors']
    result['status'] = 'PASS'
    snapshot()
    return result
