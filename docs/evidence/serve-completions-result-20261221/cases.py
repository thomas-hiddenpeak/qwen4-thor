"""Real q4t wire bodies, with separately identified fault injections."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent/'serve-completions-20261108'
REVIEW = json.loads((ROOT/'business-review-01.json').read_bytes())


def read(name):
    raw = (ROOT/'business-01'/name).read_bytes()
    assert sha256(raw).hexdigest() == REVIEW['records'][name]
    return raw.decode()


def cases(_tag):
    assert json.loads(read('result.json'))['status'] == 'FAILED'
    assert REVIEW['status'] == 'PASS_COMPLETIONS_MODELS_REVIEW'
    assert REVIEW['original_failed_result_preserved']
    rows = []

    def add(name, raw, want='reject', request=None, code=200, headers=None, expected=None, control=False):
        body = request if request is not None else plain
        media = 'text/event-stream' if body.get('stream') else 'application/json'
        rows.append(dict(name=name, raw=raw, want=want, request=body, code=code, expected=expected,
                         control=control, headers={'content-type':media, **(headers or {})}))

    for key in ('batch-json', 'batch-sse', 'best-of', 'echo', 'suffix'):
        request = json.loads(read(key+'.request.json'))['request']
        result = json.loads(read(key+'.sdk.json'))['result']
        wire = read(key+'.wire')
        add(key, wire, 'accepted', request, expected=result)
        if key == 'batch-json':
            plain, data, raw = request, result, wire
            assert len(data['choices']) == 6
        elif key == 'batch-sse':
            stream, final, source = request, result, wire
            assert final['choices'] == data['choices'] and final['usage'] == data['usage']
        elif key == 'best-of':
            assert len(result['choices']) == 2 and result['usage']['completion_tokens'] == 24

    short = json.dumps(dict(data, choices=data['choices'][:-1]))
    add('control-short', short, 5, control=True)
    add('control-206', raw, 6, code=206, control=True)
    add('short', short)
    add('206', raw, code=206)
    add('media', raw, headers={'content-type':'text/html'})
    add('range', raw, headers={'content-range':'bytes 0-1/9'})
    add('short-length', raw, headers={'content-length':'1'})
    add('mixed-transfer', raw, headers={'transfer-encoding':'chunked','content-length':str(len(raw.encode()))})
    add('duplicate', raw.replace('"index":0', '"in\\u0064ex":0,"index":0', 1))
    add('rounded-index', raw.replace('"index":0', '"index":1e-400', 1))
    add('rounded-offset', raw.replace('"text_offset":[0', '"text_offset":[1e-400', 1))
    add('bad-probability', raw.replace('"token_logprobs":[-', '"token_logprobs":[', 1))
    add('missing-tokens', raw.replace('"tokens":["B",', '"tokens":[', 1))
    add('truncated', raw[:-1])
    add('wrong-model', raw, request=dict(plain, model='other'))
    add('invalid-n', raw, 'blocked', request=dict(plain, n=True))
    add('mixed-prompt', raw, 'blocked', request=dict(plain, prompt=['a', []]))
    for key, value in [('index', 2), ('finish_reason', None), ('logprobs', None), ('text', 1)]:
        altered = deepcopy(data)
        altered['choices'][0][key] = value
        add('wrong-'+key, json.dumps(altered))
    add('total', json.dumps(dict(data, usage=dict(data['usage'], total_tokens=0))))
    add('error', json.dumps(dict(data, error={'message':'unexpected'})))
    for code in (307, 401, 429, 503, 0):
        add('status-'+str(code), '{}', str(code) if code else 'lost', code=code,
            headers={'location':'/second'} if code == 307 else {})

    parts = [json.loads(line[6:]) for line in source.splitlines() if line and line != 'data: [DONE]']
    assert len(parts) == 37

    def frames(events, tail='data: [DONE]\n\n'):
        return ''.join('data: '+json.dumps(event)+'\n\n' for event in events)+tail

    def sse(name, wire):
        add('sse-'+name, wire, request=stream)

    marker = deepcopy(parts)
    marker[1]['choices'][0]['text'] = 'data: [DONE]'
    projected = deepcopy(final)
    projected['choices'][0]['text'] = 'data: [DONE]'+final['choices'][0]['text'][1:]
    add('marker-as-text', frames(marker), 'accepted', stream, expected=projected)
    sse('false-terminal', frames(marker, ''))
    sse('cut', frames(parts, 'data: [DONE]\n'))
    sse('duplicate-done', frames(parts)+'data: [DONE]\n\n')
    sse('after-done', frames(parts)+'data: {}\n\n')
    sse('missing-choice', frames(parts[:30]+parts[-1:]))
    sse('no-usage', frames(parts[:-1]))
    sse('no-finish', frames(parts[:-2]+parts[-1:]))
    sse('early-usage', frames(parts[-1:]+parts[:-1]))
    sse('duplicate-usage', frames(parts+parts[-1:]))
    sse('after-finish', frames(parts[:6]+parts))
    sse('changed-identity', frames([dict(parts[0], id='cmpl-other')]+parts[1:]))
    sse('duplicate-key', source.replace('"usage":null', '"usage":null,"usage":null', 1))
    sse('event-error', frames(parts[:-1]+[{'error':{'message':'lost'}}]))
    add('sse-wrong-media', source, request=stream, headers={'content-type':'application/json'})
    add('sse-206', source, request=stream, code=206)
    without = [{k:v for k,v in row.items() if k != 'usage'} for row in parts[:-1]]
    result = {k:v for k,v in final.items() if k != 'usage'}
    add('no-usage-requested', frames(without), 'accepted', dict(stream, stream_options=None), expected=result)
    def echo(name, want='reject', *, reply_id='run_A', texts=('甲','甲','乙','乙'), echo=True,
             budget=0, used=0, inputs=2):
        body = dict(model='example', prompt=['甲','乙'], n=2, echo=echo, max_tokens=budget,
                    request_id='run_A', cancel_token='0'*64)
        identity = dict(id=reply_id, object='text_completion', model='example', created=42)
        choices = [dict(index=i, text=t, logprobs=None, finish_reason='length') for i,t in enumerate(texts)]
        usage = dict(prompt_tokens=inputs, completion_tokens=used, total_tokens=inputs+used)
        reply = dict(identity, choices=choices, usage=usage)
        add('review-json-'+name, json.dumps(reply), want, body, expected=reply)
        events = [dict(identity, choices=[v], usage=None) for v in choices]
        events.append(dict(identity, choices=[], usage=usage))
        add('review-sse-'+name, frames(events), want,
            dict(body, stream=True, stream_options={'include_usage':True}), expected=reply)

    echo('exact', 'accepted')
    echo('prefix', 'accepted', budget=1, used=4, texts=('甲1','甲2','乙3','乙4'))
    echo('request-id', reply_id='run_B')
    echo('zero-budget', used=1)
    echo('default-budget', budget=None, used=65)
    echo('prompt-usage', inputs=1)
    echo('wrong-echo', texts=('乙','甲','甲','乙'))
    echo('nonempty', echo=False)
    echo('extra', texts=('甲1','甲','乙','乙'))
    echo('wrong-prefix', budget=1, used=4, texts=('乙1','甲2','甲3','乙4'))
    assert len(rows) == len({r['name'] for r in rows})
    return rows
