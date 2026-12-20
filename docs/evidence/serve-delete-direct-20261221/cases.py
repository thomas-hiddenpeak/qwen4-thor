"""Build direct deletion and optional visibility samples from a saved Thor operation."""
import gzip
import json
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parent.parent


def cases():
    control = runpy.run_path(str(ROOT/'serve-response-control-targets-20261218/cases.py'))['fixtures']()
    original = next(row for row in control['rows'] if row['name']=='retrieve')
    data = json.loads(gzip.decompress((ROOT/'serve-responses-creation-receipt-20261217/observation.json.gz').read_bytes()))
    raw = data['after']['business']['wire']['remove']
    rid = original['response_id']
    result = json.loads(raw)
    assert result == dict(id=rid, object='response.deleted', deleted=True)
    rows = []
    for beta in (False, True):
        for multi in (False, True):
            suffix = '?beta=true' if beta else ''
            prefix = ('beta' if beta else 'standard')+('-multi' if multi else '')+'/'
            path = '/v1/responses/'+rid+suffix

            def add(name, want, *, wire=raw, target=path, code=200, headers=None, read=None, flag=multi):
                row = dict(name=prefix+name, target=target, code=code, headers=headers or {}, want=want,
                           multi=flag, beta=beta, raw=wire)
                if want=='deleted':
                    row['receipt'] = json.loads(wire)
                if read:
                    row.update(request=original['body'], rid=rid, read=read)
                rows.append(row)

            add('original', 'deleted')
            for field in result:
                add('missing-'+field, 'reject', wire=json.dumps({k:v for k,v in result.items() if k!=field}))
                key = '\\u%04x' % ord(field[0]) + field[1:]
                add('duplicate-'+field, 'reject', wire='{"'+key+'":false,'+raw[1:])
            for name, fields in [('id', dict(id=rid+'_other')), ('object', dict(object='response')),
                                 ('false', dict(deleted=False)), ('int', dict(deleted=1)),
                                 ('string', dict(deleted='true')), ('null', dict(deleted=None)),
                                 ('conflict', dict(error=dict(message='rejected')))]:
                add(name, 'reject', wire=json.dumps(dict(result, **fields)))
            add('cut', 'reject', wire=raw[:-1])
            add('empty', 'reject', wire='')
            add('range', 'reject', headers={'content-range':'bytes 0-9/100'})
            add('media', 'reject', headers={'content-type':'text/plain'})
            for code in (202, 206):
                add(str(code), 'reject', code=code)
            for code in (307, 308, 401, 404, 409, 429, 503):
                headers = {'location':'/unexpected'} if code in (307,308) else {}
                add(str(code), str(code), code=code, wire='{"error":{"message":"fixture"}}', headers=headers)
            add('disconnect', 'lost', code=0)
            add('visible', 'visible', code=0, read=200, wire=original['raw'])
            add('not-found', 'unknown', code=0, read=404, wire='{"error":{"message":"unavailable"}}')
            add('wrong-query', 'blocked', target=path+('&' if beta else '?')+'beta=false')
            add('wrong-flag', 'blocked', flag='false')
            add('default-beta', 'blocked')
            rows[-1]['defaults'] = {'oPeNaI-bEtA': 'assistants=v2' if multi else 'responses_multi_agent=v1'}
            target = '/v1/responses/resp_demo'+suffix
            add('anchor', 'deleted', target=target, wire=json.dumps(dict(result,id='resp_demo')))
            add('anchor-id', 'reject', target=target)
            add('anchor-lost', 'lost', target=target, code=0)
    assert len(rows)==len({r['name'] for r in rows})
    return rows
