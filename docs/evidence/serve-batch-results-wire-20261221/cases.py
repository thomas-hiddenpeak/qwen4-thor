"""Read only archived public request bodies, the recorded SDK sends and raw q4t results."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import struct
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
DATA = {
    'embeddings': ('default', 'ids', 'reduced'),
    'native-embedding': ('default', 'ids', 'reduced'),
    'moderations': ('text', 'multimodal', 'image_only'),
}


def cases():
    rows = []
    for source, samples in DATA.items():
        folder = HERE.parent/f'serve-{source}-business-20261111'
        moderation = source == 'moderations'
        path = 'moderations' if moderation else 'embeddings'
        for sample in samples:
            request = json.loads((folder/f'{sample}.request.json').read_bytes())['request']
            sdk = json.loads((folder/f'{sample}.sdk.json').read_bytes())
            send, = sdk['exchanges']
            assert sdk['ok'] and send['method'] == 'POST'
            assert urlsplit(send['url']).path == '/v1/'+path
            body = json.loads(send['body'])
            expected = dict(request)
            if not moderation:
                expected.setdefault('encoding_format', 'base64')
            assert body == expected
            raw = (folder/f'{sample}.wire').read_text()
            obj = json.loads(raw)

            def add(label, want='reject', reply=raw, code=200, headers=None, control=False):
                if not isinstance(reply, str):
                    reply = json.dumps(reply, separators=(',', ':'))
                rows.append(dict(name='/'.join([source, sample, label]), path=path, request=request,
                                 body=body, raw=reply, code=code, headers=headers or {}, control=control,
                                 model=obj['model'], want=want))

            add('original', 'accepted')
            if sample in ('text', 'default'):
                key = 'results' if moderation else 'data'
                missing = dict(obj, **{key:obj[key][:-1]})
                assert len(missing[key]) == len(body['input'])-1
                if moderation:
                    assert [r['flagged'] for r in obj[key]] == [False, True]
                add('sdk-short', len(missing[key]), reply=missing, control=True)
                add('short-batch', reply=missing)
                add('extra', reply=dict(obj, **{key:obj[key]+obj[key][:1]}))
                add('model', reply=dict(obj, model='wrong-model'))
                add('partial', code=206)
                add('content-range', headers={'content-range':'bytes 0-1/9'})
                add('length', headers={'content-length':str(len(raw.encode())+1)})
                add('truncated', reply=raw[:-1])
                add('duplicate', reply=raw[:-1] + r',"mo\u0064el":"wrong-model"}')
                add('redirect', '307', code=307, headers={'location':'/v1/other'})
                for status in (401, 429, 503):
                    add(str(status), str(status), reply='{"error":{"code":"fixture"}}', code=status)
                add('disconnect', 'lost', code=0)

            if moderation:
                first = obj['results'][0]

                def changed(field, category, value):
                    delta = deepcopy(obj)
                    delta['results'][0][field][category] = value
                    return delta

                incomplete = deepcopy(obj)
                del incomplete['results'][0]['categories']['hate']
                add('missing-category', reply=incomplete)
                add('wrong-flag', reply=changed('categories', 'violence', True))
                add('wrong-input', reply=changed('category_applied_input_types', 'violence', []))
                add('score-type', reply=changed('category_scores', 'hate', False))
                add('total-flag', reply=dict(obj, results=[dict(first, flagged=True), *obj['results'][1:]]))
                if sample == 'image_only':
                    add('unscored', reply=changed('category_scores', 'hate', 0.1))
                if sample == 'multimodal':
                    add('split-group', reply=dict(obj, results=[first, first]))
                if sample == 'text':
                    edge = changed('category_scores', 'hate', 0.5)
                    edge['results'][0]['flagged'] = edge['results'][0]['categories']['hate'] = True
                    add('threshold', 'accepted', edge)
                    add('rounded', reply=json.dumps(edge).replace('"hate": 0.5', '"hate": 0.49999999999999999'))
                    add('extra-type', reply=changed('category_applied_input_types', 'violence', ['text','image']))
                continue

            first = obj['data'][0]

            def vector(label, encoded):
                add(label, reply=dict(obj, data=[dict(first, embedding=encoded), *obj['data'][1:]]))

            add('usage', reply=dict(obj, usage=dict(obj['usage'], total_tokens=0)))
            add('index-precision', reply=raw.replace('"index":0', '"index":1e-400', 1))
            if sample == 'default':
                impossible = len(body['input'])*8192 + 1
                add('per-input-usage', reply=dict(obj, usage=dict(prompt_tokens=impossible, total_tokens=impossible)))
                add('reversed', reply=dict(obj, data=obj['data'][::-1]))
                bad = deepcopy(obj)
                bad['data'][1]['index'] = 0
                add('duplicate-index', reply=bad)
                add('rounded-usage', reply=raw.replace(str(obj['usage']['prompt_tokens'])+',',
                                                      str(obj['usage']['prompt_tokens'])+'.000000000000001,', 1))
            else:
                add('token-mismatch', reply=dict(obj, usage=dict(prompt_tokens=3, total_tokens=3)))
            if sample == 'reduced':
                vector('padding', first['embedding'][:-1] + '!')
                vector('wrong-width', first['embedding'][:-4])
                for label, item in [('nan', float('nan')), ('zero', 0.0), ('inf', float('inf'))]:
                    vector(label, base64.b64encode(struct.pack('<32f', *([item]*32))).decode())
            if sample == 'ids':
                signed = dict(first, embedding=[1, -0.0] + [0]*(len(first['embedding'])-2))
                signed_raw = json.dumps(dict(obj, data=[signed]))
                add('signed-zero', 'accepted', signed_raw)
                add('rounded', reply=signed_raw.replace('[1, -0.0', '[1.0000000000000001, -0.0'))
                vector('float-width', first['embedding'][1:])
                vector('float-type', [True, *first['embedding'][1:]])
                vector('float-norm', [0]*len(first['embedding']))
    assert len(rows) == len({r['name'] for r in rows})
    return rows
