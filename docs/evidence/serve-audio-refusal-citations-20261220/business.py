"""Exercise a real generated audio ID, stored history and original citation offsets."""
import base64
from contextlib import closing
from copy import deepcopy
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl


def run(port, ca, keys, model, out, get, proc, ingress):
    root = Path(__file__).resolve().parents[2]
    issued = json.loads((root/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())
    revision = str(issued['publication']['publication_revision'])
    assert revision == '794'
    result = dict(requests=[], answers={}, status='INCOMPLETE')
    context = ssl.create_default_context(cafile=ca)
    chat, pre = '/v1/chat/completions', '/v1/chat/preflight'
    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
    def call(name, path, payload=None, status=200, owner='alpha'):
        assert len(result['requests']) < 16
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        body = None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, separators=(',', ':'), ensure_ascii=False).encode()
            (out/(name+'.request')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1', port, timeout=84, context=context)) as client:
            client.request('POST' if body else 'GET', path, body, headers)
            response = client.getresponse()
            raw = response.read(2 << 20)
        assert len(raw) < 2 << 20 and not any(k.encode() in raw for k in keys.values())
        (out/(name+'.wire')).write_bytes(raw)
        result['requests'].append(dict(name=name, owner=owner, method='POST' if body else 'GET',
            path=path, actual=response.status, expected=status,
            request=hashlib.sha256(body or b'').hexdigest(), reply=hashlib.sha256(raw).hexdigest()))
        (out/'progress.json').write_text(json.dumps(result))
        print(name, response.status, flush=True)
        assert response.status == status, name
        check()
        if name == 'long_sse':
            events = [line[5:].strip() for line in raw.splitlines() if line.startswith(b'data:')]
            assert events[-1] == b'[DONE]'
            chunks = [json.loads(data) for data in events[:-1]]
            ids = {chunk['id'] for chunk in chunks}
            assert len(ids) == 1 and chunks[-1]['usage'] and chunks[-1]['choices'] == []
            parts = [choice for chunk in chunks for choice in chunk['choices']]
            assert [p['finish_reason'] for p in parts if p['finish_reason']] == ['stop']
            return ids.pop(), ''.join(p['delta'].get('content') or '' for p in parts)
        return json.loads(raw)

    common = dict(model=model, temperature=0, enable_thinking=False)
    spoken = 'Hello, this is a native speech test.'
    audio = call('speech', chat, dict(common, messages=[dict(role='user',
        content='Repeat exactly this sentence without adding words: '+spoken)],
        modalities=['audio'], audio=dict(voice='ryan', format='wav'), stream=False, store=True))
    clip = audio['choices'][0]['message']['audio']
    assert clip['transcript'] == spoken and base64.b64decode(clip['data'],validate=True).startswith(b'RIFF')
    citation = dict(type='url_citation', url_citation=dict(
        start_index=0, end_index=0, title='Project records', url='https://example.org/rule'))
    for short in (True, False):
        tag = 'short' if short else 'long'
        text = ('请勿修改原始项目记录。' * 4 if short else '只读') + '😀'
        assert (len(spoken) < len(text)) is short
        span = deepcopy(citation)
        span['url_citation'].update(start_index=len(text)-2, end_index=len(text))
        first = dict(role='assistant', content=[dict(type='refusal', refusal=text)],
                     annotations=[span], audio=dict(id=clip['id']), refusal='Read only.' if short else None)
        messages = [first, dict(role='user', content='From this record, return only the numeric '
            'publication_revision. Record: '+json.dumps(dict(publication_revision=int(revision))))]
        body = dict(common, messages=messages, max_completion_tokens=48, store=True, stream=not short)
        if not short:
            body['stream_options'] = dict(include_usage=True)
        checked = call(tag+'_plan', pre, dict(request=body, include_prompt=True))
        prompt = checked['prompt']
        assert prompt.count(text) == prompt.count(spoken) == 1
        assert text+'\n'+spoken+('\n\nRead only.' if short else '')+'\n\n[Assistant message annotations' in prompt
        if short:
            invalid = deepcopy(body)
            invalid['messages'][0]['annotations'][0]['url_citation']['end_index'] += 1
            bad = call('invalid', chat, invalid, 400)
            assert bad['error']['param'] == 'messages[0].annotations[0].url_citation.end_index'
            foreign = call('foreign', chat, body, 404, 'beta')
            assert foreign['error']['code'] == 'audio_not_found'
            answer = call('short_json', chat, body)
            assert answer['choices'][0]['finish_reason'] == 'stop'
            cid, text_answer = answer['id'], answer['choices'][0]['message']['content']
        else:
            cid, text_answer = call('long_sse', chat, body)
        result['answers'][tag] = text_answer
        history = call(tag+'_messages', chat+'/'+cid+'/messages')
        row = history['data'][0]
        assert row['original_content_parts'] == first['content']
        assert row['audio'] == first['audio'] and row['annotations'] == [span]
        assert row['content'] is None and row['content_parts'] is None
        assert row['refusal'] == (first['refusal'] or text)
        assert history['data'][1]['content'] == messages[1]['content']
    assert result['answers'] == dict(short=revision, long=revision), result['answers']
    result['status'] = 'PASS'
    return result
