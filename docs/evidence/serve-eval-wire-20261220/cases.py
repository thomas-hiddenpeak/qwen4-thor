"""Perturb only the reply for an original keyed lookup of a definition or run."""
import json
import runpy


def fixtures(evidence):
    source = runpy.run_path(str(evidence/'serve-eval-write-recovery-20261217/receipts.py'))['cases']()
    cases, auth = [], []
    for row in source['rows']:
        body = row['reply']
        text = json.dumps(body, separators=(',', ':'), ensure_ascii=False)

        def add(label, raw=text, code=200, result='reject', **headers):
            cases.append(dict(name=row['name']+'/'+label, target=row['target'], request=row['body'],
                              key=row['key'], status=code, headers=headers, raw=raw, result=result,
                              reply=body if result=='ok' else None))

        if row['status'] == 409:
            add('conflict', code=409, result='409')
            continue
        assert row['status'] == 200
        auth.append(row)
        size = len(text.encode())
        add('original', result='ok')
        add('sized', result='ok', **{'content-length':str(size)})
        add('chunked', result='ok', **{'transfer-encoding':'chunked'})
        add('case', result='ok', **{'content-type':'Application/JSON ; charset=utf-8'})
        for code in (201, 202, 206):
            add(str(code), code=code)
        for name, headers in [('range', {'content-range':'bytes 0-12/13'}),
                              ('length', {'content-length':str(size+2)}),
                              ('conflict', {'content-length':str(size), 'transfer-encoding':'chunked'}),
                              ('transfer', {'transfer-encoding':'unknown'}),
                              ('encoding', {'content-encoding':'unknown'}),
                              ('type', {'content-type':'text/plain'})]:
            add(name, **headers)
        for key in ('id', r'\u0069d', 'object', 'created_at'):
            add('duplicate-'+key, '{"'+key+'":null,'+text[1:])
        add('metadata', r'{"extra":[{"item":0,"\u0069tem":1}],'+text[1:])
        add('invalid-utf8', '{"extra":"@bad@",'+text[1:])
        add('incomplete', text[:-1])
        if 'eval_id' in body:
            for key in ('eval_id', 'status', 'result_counts', 'per_model_usage'):
                add('duplicate-'+key, '{"'+key+'":null,'+text[1:])
            add('count', text.replace('"total":', '"total":9,"total":', 1))
            add('underflow', text.replace('"errored":0', '"errored":1e-500', 1))
            if body['per_model_usage']:
                assert '"prompt_tokens":85' in text
                add('usage', text.replace('"prompt_tokens":85', '"prompt_tokens":85.0000000000000001'))
                add('calls', text.replace('"invocation_count":1', '"invocation_count":null,"invocation_count":1'))
        for code in (307, 308, 401, 503, 'lost'):
            add(str(code), '{"error":{"message":"fixture"}}', code, str(code))
    assert len(cases) == len({c['name'] for c in cases})
    return dict(rows=cases, capabilities=source['capabilities']), dict(rows=auth, capabilities=source['capabilities'])


def reads(auth):
    rows = []
    run = next(r['reply'] for r in auth['rows'] if r['name'] == 'run-final')
    for route in ('detail', 'list', 'continuation'):
        parent, key = run['eval_id'], run['id']
        page = dict(object='list', data=[run], first_id=key, last_id=key, has_more=False)
        body = run if route == 'detail' else page
        text = json.dumps(body, separators=(',', ':'))
        prior = 'evalrun_first'
        first = dict(object='list', data=[dict(run, id=prior)], first_id=prior, last_id=prior, has_more=True)

        def add(name, raw=text, status=200, ok=False, mime='application/json'):
            rows.append(dict(name=route+'/'+name, route=route, parent=parent, key=key, first=first,
                             raw=raw, status=status, mime=mime, result='ok' if ok else 'reject',
                             reply=body if ok else None))

        add('original', ok=True)
        add('case', ok=True, mime='Application/JSON ; charset=utf-8')
        add('201', status=201)
        add('206', status=206)
        add('type', mime='text/plain')
        add('object', '{"object":null,'+text[1:])
        add('nested', text.replace('"total":', '"total":false,"total":', 1))
        add('parent', text.replace(parent, 'eval_other'))
        add('precision', text.replace('"prompt_tokens":85', '"prompt_tokens":85.0000000000000001'))
        if route == 'detail':
            add('id', text.replace(key, 'evalrun_other'))
        else:
            add('flag', json.dumps(dict(page, has_more='false')))
            add('cursor', json.dumps(dict(page, first_id='evalrun_other')))
            add('last', '{"last_id":null,'+text[1:])
        if route == 'continuation':
            add('repeat', text.replace(key, prior))
    assert len(rows) == len({r['name'] for r in rows})
    return rows
