"""Replay recorded JSON and SSE through the high-level client, offline."""
from copy import deepcopy
from email.message import Message
from io import BytesIO
import json
import gzip
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def fixtures():
    samples = HERE.parent / 'serve-sampling-20261108/business-01'
    for label in ('features', 'final', 'tool', 'truncated', 'strict', 'default'):
        folder = samples if label in ('strict','default') else HERE
        request = json.loads((folder / (label+'.request.json')).read_bytes())
        file = folder / (label+'.wire')
        raw = (gzip.decompress(file.with_suffix('.wire.gz').read_bytes())
               if folder == HERE else file.read_bytes()).decode()
        stream = request.get('stream')
        mime = 'text/event-stream' if stream else 'application/json'

        def case(suffix, wire=raw, body=request, expected='ok'):
            return dict(label=label + suffix, body=body, mime=mime, raw=wire, expected=expected)
        yield case('', expected='structured_output_incomplete' if label=='truncated' else 'ok')
        if label == 'default':
            yield case('_object', body=dict(request, response_format=dict(type='json_object')), expected='invalid')
            continue
        if label in ('tool','truncated'):
            continue
        obj = dict(request, response_format=dict(type='json_object'))
        yield case('_object', body=obj)
        if label=='features':
            continue
        for index in range(request.get('n',1)):
            def edit(content):
                if not stream:
                    envelope = json.loads(raw)
                    envelope['choices'][index]['message']['content'] = content
                    return json.dumps(envelope)
                rows, seen = [], 0
                for line in raw.splitlines(keepends=True):
                    if line.startswith('data: {'):
                        event = json.loads(line[6:])
                        for c in event['choices']:
                            if c['index']==index and c['delta'].get('content'):
                                c['delta']['content']=content if not seen else ''
                                seen+=1
                        line='data: '+json.dumps(event)+'\r\n'
                    rows.append(line)
                assert seen
                return ''.join(rows)

            for name, text in (
                    ('array','[{"answer":"42"}]'), ('scalar','42'), ('cut','{"a":'),
                    ('dupe','{"a":{"x":1,"\\u0078":2}}'), ('multiple','{}{}'),
                    ('nonfinite','{"a":NaN}'), ('surrogate','{"m":"\\udfff"}'),
                    ('bad_key','{"\\ud800":1}'), ('deep','{"a":'+'['*64+']'*64+'}')):
                yield case('_%s_%d'%(name,index), edit(text), expected='invalid')
            yield case('_shape_'+str(index),edit('{"wrong":null}'), expected='invalid')
            yield case('_exact_'+str(index),edit('{"__proto__":1e400,"n":9007199254740993,"a":"✅"}'),body=obj)
    # Use independent nonstreaming controls for byte and key limits.
    source = json.loads(gzip.decompress((HERE/'final.wire.gz').read_bytes()))
    obj = json.loads((HERE/'final.request.json').read_bytes())
    obj['response_format']=dict(type='json_object')
    def boundary(label, content, expected):
        source['choices'][0]['message']['content']=content
        return dict(label=label, body=obj, mime='application/json',
                    raw=json.dumps(source), expected=expected)
    for name,count in [('at',0),('over',1)]:
        expected = 'invalid' if count else 'ok'
        yield boundary('bytes_'+name, '{"k":"'+('界'*349522)+'aa'+'x'*count+'"}', expected)
        keys={str(i):0 for i in range(32767)}
        keys['0']=[0]* (1+count)
        yield boundary('keys_'+name,json.dumps(keys,separators=(',',':')),expected)
def replay(case):
    api = chat.ChatClient('http://127.0.0.1:1/v1')
    requests = []

    def capture(request, **kwargs):
        requests.append(json.loads(request.data))
        response = BytesIO(case['raw'].encode())
        response.headers, response.status = Message(), 200
        response.headers['Content-Type'] = case['mime']
        return response

    api.opener.open = capture
    try:
        answer = api.complete(case['body'])
        outcome = 'ok'
    except chat.RemoteError as exc:
        assert exc.status == 200 and exc.automatic_retry_safe is False
        outcome = exc.code
    except chat.ProtocolError:
        outcome = 'invalid'
    assert not requests or requests == [case['body']]
    return [outcome, len(requests)]


rows = list(fixtures())
if '--fixtures' in sys.argv:
    print(json.dumps(rows))
else:
    print(json.dumps({row['label']: replay(row) for row in rows}, indent=2))
