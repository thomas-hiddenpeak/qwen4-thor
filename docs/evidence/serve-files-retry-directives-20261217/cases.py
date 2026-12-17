"""Real Files refusal and empty response with transport variations."""
import gzip
import json
from pathlib import Path


def cases(source):
    wires = json.loads(gzip.decompress(Path(source).read_bytes()))
    raw = wires['refused.wire']
    code = json.loads(raw)['error']['code']
    assert code == 'file_list_memory_exhausted'
    out = {}
    def add(name, headers=None, body=raw, delay=None, cancel=False):
        out[name] = dict(headers={'content-type':'application/json', **(headers or {})},
                         raw=body, delay=delay, cancel=cancel, success=wires['peer.wire'])

    add('ordinary', delay=0)
    add('permitted', {'x-should-retry':'true'}, delay=0)
    add('short', {'retry-after-ms':'40'}, delay=40)
    add('cancel', {'retry-after-ms':'350'}, delay=350, cancel=True)
    add('zero', {'retry-after':'0'}, delay=0)
    for name,headers in {
        'false':{'x-should-retry':'false'},'capital':{'x-should-retry':'FALSE'},
        'conflict':{'x-should-retry':'true, false'},'unknown':{'x-should-retry':'unexpected'},
        'later':{'retry-after':'120'},'date':{'retry-after':'Sun, 18 Oct 2037 06:30:00 GMT'},
        'long-ms':{'retry-after-ms':'60000'},'negative':{'retry-after-ms':'-1'},
        'ambiguous':{'retry-after-ms':'1','retry-after':'3600'},'fraction':{'retry-after':'0.1'},
        'two-delays':{'retry-after-ms':'1, 2'},'oversized-delay':{'retry-after-ms':'9'*512},
        'partial':{'content-range':'bytes 0-5/36'},'ambiguous-type':{'content-type':'application/json, text/plain'},
        'other-type':{'content-type':'application/problem+json'}}.items():
        add(name,headers)
    add('duplicate',body=raw.replace('"code":','"code":"other","code":'))
    add('duplicate-escape',body=raw.replace('"code":','"co\\u0064e":"other","code":'))
    add('top-level',body=json.dumps(json.loads(raw)['error']))
    add('padded',body=raw.ljust(65536))
    add('truncated',body=raw[:-1])
    add('storage',body=raw.replace(code,'object_reply_memory_exhausted'))
    return out


def boundaries(source):
    wires = json.loads(gzip.decompress(Path(source).read_bytes()))
    base = cases(source)['ordinary']
    return {'one-second':dict(base,headers={'content-type':'application/json','retry-after':'1'},delay=1000),
            'over':dict(base,headers={'content-type':'application/json','retry-after-ms':'1001'},delay=None),
            'below-cap':dict(base,raw=wires['refused.wire'].ljust(65535)),
            'quoted':dict(base,raw=wires['refused.wire'].replace('Insufficient','报告: "A"'.replace('"','\\"'))),
            'empty-hint':dict(base,headers={'content-type':'application/json','retry-after':''},delay=None)}
