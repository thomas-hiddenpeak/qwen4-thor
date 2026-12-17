"""Replay real successful pages in same-record and interrupted traversals."""
import gzip
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/'.git').exists())


def cases():
    wire=json.loads(gzip.decompress((HERE/'wire.json.gz').read_bytes()))
    rows={r['name']:r for r in json.loads(gzip.decompress((HERE/'requests.json.gz').read_bytes()))}
    dense=ROOT/'docs/evidence/serve-dense-chat-page-20261217/wire.json.gz'
    denied=json.loads(gzip.decompress(dense.read_bytes()))['denied.wire']
    assert json.loads(denied)['error']['code']=='chat_page_memory_exhausted'
    cid=json.loads(wire['create-a.wire'])['id']
    a,b=[rows['first-'+n]['history'][0] for n in ('a','b')]
    assert a!=b
    tests={}
    def add(name,first,second,outcome,*,left='a',right='b',strict=False,pressure=False):
        steps=[]
        cursor=json.loads(wire['first-a.wire'])['last_id']
        for label,token in [('first-'+left,first),('last-'+right,second)]:
            if token is False:break
            headers={'content-type':'application/json'}
            if token is not None:headers['x-q4t-chat-history']=token
            query=dict(order='asc',limit='1')
            if label.startswith('last-'):query['after']=cursor
            steps.append(dict(query=query,status=200,body=wire[label+'.wire'],headers=headers))
        if pressure:
            steps.insert(0,dict(query=dict(order='asc',limit='2'),status=503,body=denied,
                                headers={'content-type':'application/json'}))
        original=json.loads(wire['create-'+left+'.request'])['messages'] if outcome=='ok' else None
        tests[name]=dict(id=cid, count=2,size=2 if pressure else 1,strict=strict,
                         steps=steps,original=original,outcome=outcome,shrink=pressure)
    add('a',a,a,'ok',right='a')
    add('b',b,b,'ok',left='b',strict=True)
    add('a-b',a,b,'invalid')
    add('b-a',b,a,'invalid',left='b',right='a')
    add('a-b-strict',a,b,'invalid',strict=True)
    add('legacy',None,None,'ok',right='a')
    add('strict-legacy',None,False,'invalid',strict=True)
    add('stripped',a,None,'invalid')
    add('appearing',None,b,'invalid')
    add('duplicate',a,a+', '+a,'invalid')
    add('malformed','f'*31,False,'invalid')
    add('upper',a,a.upper(),'invalid')
    add('empty','',False,'invalid')
    add('pressure-a',a,a,'ok',right='a',strict=True,pressure=True)
    add('pressure-a-b',a,b,'invalid',pressure=True)
    add('bad-option',False,False,'invalid',strict=1)
    mixed=ROOT/'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz'
    captures=json.loads(gzip.decompress(mixed.read_bytes()))
    data=[r for p in captures[3:5] for r in json.loads(p['body'])['data']]
    original=captures[1]['request']['messages']
    assert len(data)==6 and original[3]['tool_calls'][0]['id']==original[4]['tool_call_id']
    def page(start,count,token):
        block=data[start:start+count]
        query=dict(order='asc',limit=str(count))
        if start:query['after']=data[start-1]['id']
        return dict(status=200,body=json.dumps(dict(object='list',data=block,first_id=block[0]['id'],
            last_id=block[-1]['id'],has_more=start+count<6)),query=query,
            headers={'content-type':'application/json','x-q4t-chat-history':token})
    head=page(0,4,a)
    refusal=dict(query=dict(order='asc',limit='4',after=data[3]['id']),body=denied,status=503,
                 headers={'content-type':'application/json'})
    for n,tags in [('same',[a,a]),('changed',[b]),('late',[a,b])]:
        tests['tool-'+n]=dict(id=captures[3]['path'].split('/')[4],count=6,size=4,strict=True,shrink=True,
            outcome='ok' if n=='same' else 'invalid',original=original if n=='same' else None,
            steps=[head,refusal]+[page(4+k,1,tag) for k,tag in enumerate(tags)])
    return tests
