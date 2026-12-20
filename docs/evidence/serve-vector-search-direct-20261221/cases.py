"""Preserve the native project query and mutate one contract at a time."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def cases():
    native = json.loads((ROOT/'serve-vector-file-filters-20261130/capacity.json').read_bytes())
    exchanges = [r['wire'] for role in native['roles'].values() for r in role['sdk']['exchanges']
                 if isinstance(r['wire'].get('reply'),dict)
                 and r['wire']['reply'].get('object')=='vector_store.search_results.page']
    hit, = [v for v in exchanges[0]['reply']['data']]
    first = exchanges[0]
    request, page = first['body'], first['reply']
    store = first['path'].split('/')[3]
    assert hit['attributes']['revision']==628 and hit['score']==0.5
    rows = []

    def add(name, want='reject', *, body=request, result=page, raw=None, identifier=store, code=200, headers=None):
        row = dict(name=name, want=want, request=body, store=identifier, code=code, headers=headers or {},
                   raw=raw if raw is not None else json.dumps(result, ensure_ascii=False))
        if want=='page':
            row['receipt'] = result
        rows.append(row)

    assert len(exchanges)==3
    for i, wire in enumerate(exchanges):
        assert wire['status']==200 and wire['method']=='POST' and not wire['query'] and wire['path']==first['path']
        add(f'native-{i}', 'page', body=wire['body'], result=wire['reply'])
    add('anchor','page', identifier='vs_demo')
    add('anchor-query', result=dict(page, search_query=['other']), identifier='vs_demo')
    add('anchor-lost', 'lost', code=0, identifier='vs_demo')
    for k in page:
        add('missing-'+k, result={f:v for f,v in page.items() if f!=k})
    for k, value in [('next_page','cursor'),('has_more',True),('object','list'),('data',None),
                     ('search_query','query'),('extra',False)]:
        add('bad-'+k, result=dict(page, **{k:value}))
    add('more', result=dict(page, has_more=True, next_page='continue'))
    add('too-many', result=dict(page, data=[hit,hit]))
    add('rewritten', 'page', body=dict(request,rewrite_query=True),result=dict(page,search_query=['changed']))
    add('lost-query', body=dict(request,query=['first','second'],rewrite_query=True))
    add('reordered-query', body=dict(request,query=['first','second']), result=dict(page,search_query=['second','first']))
    add('multiple', 'page', body=dict(request,query=['first','second']), result=dict(page,search_query=['first','second']))
    add('threshold', 'page', body=dict(request,ranking_options=dict(ranker='none',score_threshold=0.5)))
    add('below', body=dict(request,ranking_options=dict(score_threshold=0.5001)))
    for name, change in [
        ('zero',dict(score=0)), ('negative',dict(score=-1)), ('large',dict(score=1.1)), ('bool',dict(score=True)),
        ('no-id',dict(file_id='file_')), ('path',dict(file_id='file_a/b')), ('empty-name',dict(filename='')),
        ('invalid-content',dict(content=[dict(type='image',text='bad')])), ('missing-text',dict(content=[])),
        ('extra-fragment',dict(content=hit['content']*2)), ('empty-text',dict(content=[dict(type='text',text='')])),
        ('attrs',dict(attributes=None)), ('wrong-revision',dict(attributes={'':'发行','revision':627})),
        ('foreign',dict(foreign=True)), ('strange',dict(attributes=dict(hit['attributes'],x=[1]))),
        ('oversize',dict(attributes=dict(hit['attributes'],x='值'*513)))]:
        add(name, result=dict(page,data=[dict(hit,**change)]))
    for field in hit:
        add('absent-'+field, result=dict(page,data=[{k:v for k,v in hit.items() if k!=field}]))
    add('no-attrs', 'page', body=dict(request,filters=None), result=dict(page,data=[dict(hit,attributes=None)]))
    second = dict(hit,score=0.4,content=[dict(type='text',text='Second chunk')])
    pair = dict(request, max_num_results=2)
    add('two-chunks', 'page', body=pair, result=dict(page,data=[hit,second]))
    add('order', body=pair, result=dict(page,data=[second,hit]))
    add('tie', body=pair, result=dict(page,data=[dict(hit,file_id='file_z'),dict(hit,file_id='file_a')]))
    add('name-changed', body=pair, result=dict(page,data=[hit,dict(second,filename='other')]))
    add('attrs-changed', body=pair, result=dict(page,data=[hit,dict(second,attributes=dict(hit['attributes'],x=1))]))
    raw = json.dumps(page)
    add('native-score', 'page', result=dict(page,data=[dict(hit,score=0.4)]),
        raw=raw.replace('"score": 0.5','"score": 0.40000000000000002'))
    add('rounded-score', raw=raw.replace('"score": 0.5','"score": 0.4999999999999999999'))
    add('rounded-attr', raw=raw.replace('"revision": 628','"revision": 628.0000000000000001'))
    add('duplicate', raw=raw.replace('"score":',r'"sc\u006fre":0.3,"score":'))
    add('cut', raw=raw[:-1])
    add('partial', headers={'content-range':'bytes 0-9/100'})
    add('media', headers={'content-type':'text/plain'})
    for code in (202,206):
        add(str(code), code=code)
    for code in (307,308,401,404,409,429,503):
        add(str(code), str(code), code=code, raw='{"error":{"message":"fixture"}}',
            headers={'location':'/unexpected'} if code in (307,308) else {})
    for k,value in [('query',[]),('filters',dict(type='eq')),('max_num_results',None),
                    ('rewrite_query',1),('ranking_options',dict(score_threshold=None)),('page','cursor')]:
        add('invalid-'+k,'blocked',body=dict(request,**{k:value}))
    add('invalid-id','blocked',identifier=store+'?beta=true')
    assert len(rows)==len({r['name'] for r in rows})
    return rows
