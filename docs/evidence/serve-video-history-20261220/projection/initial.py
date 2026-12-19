"""One TLS scenario with isolated ownership and projected path controls."""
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
        assert len(result['requests']) < 13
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

    import struct
    import zlib

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data)))

    # A standalone PNG geometry fixture. Valid pixels, invalid shape.
    narrow = (b'\x89PNG\r\n\x1a\n'
              + chunk(b'IHDR', struct.pack('>IIBBBBB', 201, 1, 8, 2, 0, 0, 0))
              + chunk(b'IDAT', zlib.compress(bytes(1 + 201 * 3)))
              + chunk(b'IEND', b''))
    fid = upload('geometry', 'pixel.png', narrow)
    image = dict(type='input_image', detail='low', file_id=fid)
    # A real IHDR followed by EOF to exercise post-admission failure.
    header = (root/'tests/fixtures/file_images/original.png').read_bytes()[:33]
    url = 'data:image/png;base64,' + base64.b64encode(header).decode()
    broken = dict(type='input_image', detail='low', image_url=url)
    first = dict(type='input_file', file_id=forward)

    def msg(image):
        row = dict(clip('assistant', forward), content=[first, image])
        return request(row, store=False, temperature=0, max_output_tokens=96)

    def tool(image):
        body = msg(image)
        body['input'][:1] = [
            dict(type='function_call', name='panel', call_id='p', arguments='{}'),
            dict(type='function_call_output', call_id='p', output=[first, image])]
        return body

    for case, make, at in [('message', msg, 'input[0].content[1]'),
                           ('tool', tool, 'input[1].output[1]')]:
        for route, path in [('count', counter), ('create', api)]:
            key = case + '-geometry-' + route
            err = call(key, path, make(image), 400).get('error', {})
            if (err.get('code'), err.get('param')) != ('media_geometry_invalid', at):
                result['errors'].append([key, err])
        counted = call(case+'-decode-count', counter, make(broken))
        result['counts'][case] = counted.get('input_tokens')
        if not result['counts'][case]:
            result['errors'].append([case, 'header', counted])
        err = call(case+'-decode', api, make(broken), 400).get('error', {})
        if (err.get('code'), err.get('param')) != ('media_decode_invalid', at+'.image_url'):
            result['errors'].append([case, 'decode', err])
    chat = dict(model=model, messages=[dict(role='user', content=[
        dict(type='image_url', image_url=dict(url=url, detail='low'))])], max_tokens=64)
    err = call('direct', '/v1/chat/completions', chat, 400).get('error', {})
    if (err.get('code'), err.get('param')) != ('media_decode_invalid', 'messages[0].content[0].image_url'):
        result['errors'].append(['chat', err])
    check_answer('recovered', request(clip('assistant', forward)), 'red', 'blue')
    snapshot()
    assert len(result['requests']) == 13 and not result['errors'], result['errors']
    result['status'] = 'PASS'
    snapshot()
    return result
