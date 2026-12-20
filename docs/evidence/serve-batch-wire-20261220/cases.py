"""One receipt POST or a single status GET. No original write is replayed."""
import json
import runpy


def fixtures(evidence):
    def cases(directory):
        return runpy.run_path(str(evidence/directory/'cases.py'))['fixtures']()

    batch = cases('serve-sdk-batch-receipts-20261218')
    status = cases('serve-cancellation-readback-20261220')[0]
    activity = next(c for c in cases('serve-read-after-loss-20261220') if c['name'] == 'vector/original')
    assert status['name'] == 'batch/original'
    rows = []
    for op, original in zip(('lookup', 'final', 'cancel', 'activity'), [*batch['rows'][:2], status, activity]):
        write = op in ('lookup', 'final')
        value = original['reply']
        raw = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
        size = len(raw.encode())

        def add(name, body=raw, code=200, expected='reject', **headers):
            rows.append(dict(name=op+'/'+name, action=op, code=code, raw=body, headers=headers,
                             target=original.get('target'), request=original.get('body'), result=expected,
                             reply=value if expected == 'ok' else None))

        add('original', expected='ok')
        add('length', expected='ok', **{'content-length':str(size)})
        add('chunked', expected='ok', **{'transfer-encoding':'chunked'})
        add('mime', expected='ok', **{'content-type':'Application/JSON ; charset=UTF-8'})
        for code in (202, 206):
            add(str(code), code=code)
        for name, headers in [('range', {'content-range':'bytes 0-1/2'}),
                              ('mismatch', {'content-length':str(size+1)}),
                              ('length-list', {'content-length':f'{size}, {size}'}),
                              ('ambiguous', {'transfer-encoding':'chunked', 'content-length':str(size)}),
                              ('transfer', {'transfer-encoding':'other'}),
                              ('encoding', {'content-encoding':'unknown'}),
                              ('empty', {'content-encoding':''}),
                              ('type', {'content-type':'text/plain'})]:
            add(name, **headers)
        for field in (r'\u0069d', 'status', 'object', 'request_counts') if write else (r'\u0069d', 'status'):
            add('duplicate-'+field, '{"'+field+'":null,'+raw[1:])
        add('nested', r'{"other":[{"id":0,"\u0069d":1}],'+raw[1:])
        add('utf8', '{"extra":"@bad@",'+raw[1:])
        add('truncated', raw[:-1])
        for code in (401, 409, 503):
            add(str(code), '{"error":{"message":"fixture","code":"observe"}}', code, str(code))
        if write:
            needle = '"total":'+str(value['request_counts']['total'])
            assert needle in raw
            add('integral', raw.replace(needle, needle+'.0e0', 1), expected='ok')
            add('fractional-count', raw.replace(needle, needle+'.000000000000000000001', 1))
            add('underflow', raw.replace('"failed":0', '"failed":1e-500', 1))
            stamp = '"created_at":'+str(value['created_at'])
            add('fractional-time', raw.replace(stamp, stamp+'.00000000000000001', 1))
            add('metadata', raw.replace('"scope":', '"scope":"other","scope":', 1))
            if op == 'final':
                add('usage', raw.replace('"input_tokens":85', '"input_tokens":85.00000000000000001'))
    assert len(rows) == len({r['name'] for r in rows})
    return dict(rows=rows, capabilities=batch['capabilities'], key=batch['key'])
