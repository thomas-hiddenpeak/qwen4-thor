"""Compare readers against recorded q4t messages and a real page reservation error."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

EVIDENCE = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())/'docs/evidence'
DENSE = EVIDENCE/'serve-dense-chat-page-20261217/wire.json.gz'
MIXED = EVIDENCE/'serve-chat-mixed-history-20261212/http.json.gz'


def cases():
    wire = json.loads(gzip.decompress(DENSE.read_bytes()))
    capture = json.loads(gzip.decompress(MIXED.read_bytes()))
    cid = capture[3]['path'].split('/')[4]
    rows = [r for p in capture[3:5] for r in json.loads(p['body'])['data']]
    messages = capture[1]['request']['messages']
    assert len(rows) == 6 and messages[3]['tool_calls'][0]['id'] == messages[4]['tool_call_id']
    assert json.loads(messages[4]['content']) == {'revision':762}
    denied = wire['denied.wire']
    assert json.loads(denied)['error']['code'] == 'chat_page_memory_exhausted'
    # Each step states the expected request before choosing the response.
    def step(limit, offset=0, status=503, raw=denied, headers=None):
        query = dict(limit=str(limit), order='asc')
        if offset:
            query['after'] = rows[offset-1]['id']
        return dict(query=query, status=status, body=raw,
                    headers={'content-type':'application/json', **(headers or {})})

    def page(start, count, **edits):
        output = deepcopy(rows[start:start+count])
        if edits:
            output[0].update(edits)
        raw = dict(object='list', data=output, first_id=output[0]['id'], last_id=output[-1]['id'],
                   has_more=start + len(output) < 6)
        return step(count, start, 200, json.dumps(raw, ensure_ascii=False))

    tests = {}
    def add(name, steps, outcome, size=4, count=6, shrink=True):
        tests[name] = dict(id=cid, size=size, count=count, shrink=shrink,
                           steps=steps, outcome=outcome, original=messages if outcome=='ok' else None)

    head, tail = page(0,4), [page(4,1),page(5,1)]
    add('normal', [head, page(4,4)], 'ok')
    add('first', [step(4),page(0,2),page(2,2),page(4,2)], 'ok')
    add('after-tool', [head,step(4,4),*tail], 'ok')
    add('unknown-count', [head,step(4,4),page(4,2)], 'ok', count=None)
    add('two-refusals', [step(4),page(0,2),page(2,2),step(2,4),*tail], 'ok')
    add('retry-permitted', [head,step(4,4,headers={'x-should-retry':'true'}),*tail], 'ok')
    add('bounded', [step(n) for n in (100,16,8,4,2,1)], '503', size=100, count=None)
    add('one-row-left', [page(0,5),step(5,5)], '503', size=5)
    add('one-row-limit', [step(1)], '503', size=1)
    add('bad-option', [], 'invalid', shrink='false')
    add('wrong-call', [head,step(4,4),page(4,1,tool_call_id='other'),tail[-1]], 'invalid')
    add('wrong-row', [head,step(4,4),page(4,1,id=rows[3]['id'])], 'invalid')
    add('lost-access', [head,step(4,4),step(1,4,404,wire['foreign.wire'])], '404')
    add('failure-at-one', [head,step(4,4),step(1,4)], '503')
    add('bad-200', [head,step(4,4),step(1,4,200,raw=tail[0]['body'],
                                      headers={'content-range':'bytes 0-1/12'})], 'invalid')
    add('cut-body', [head,step(4,4),step(1,4,200,raw=tail[0]['body'][:-2])], 'invalid')
    for name, headers in {
            'do-not-retry': {'x-should-retry':'false'}, 'conflicting': {'x-should-retry':'true, false'},
            'delay': {'retry-after':'1'}, 'delay-ms': {'retry-after-ms':'20'},
            'wrong-type': {'content-type':'text/plain'}, 'two-types': {'content-type':'application/json, application/json'},
            'partial': {'content-range':'bytes 0-17/20'}}.items():
        add(name,[head,step(4,4,headers=headers)],'503')
    for name, raw in {
            'other': denied.replace('chat_page_memory_exhausted','object_reply_memory_exhausted'),
            'ambiguous': denied.replace('"code":','"code":"different","code":'),
            'top-level': json.dumps(json.loads(denied)['error']),
            'large': denied.ljust(65536), 'truncated': denied[:-3]}.items():
        add(name, [head,step(4,4,raw=raw)], '503')
    add('throttled', [head,step(4,4,429)], '429')
    add('different-status', [head,step(4,4,502)], '502')

    small = step(1, status=200, raw=wire['small.wire'])
    next_page = step(1, status=200, raw=wire['next.wire'])
    next_page['query']['after'] = json.loads(small['body'])['last_id']
    tests['real-pages'] = dict(id=json.loads(wire['create.wire'])['id'], size=100, count=2,
                              shrink=True, steps=[step(100),small,next_page], outcome='ok',
                              original=json.loads(wire['create.json'])['messages'])
    return tests
