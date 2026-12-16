"""Exercise SDK retries after lost stored Chat responses on a single private instance."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def memory(key):return int((leaf/('memory.'+key)).read_text())
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    def check():
        assert proc.poll() is None and get('/readyz')[0]==200
        assert Path('/proc',str(proc.pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def watch(label):
        check()
        assert ingress.poll() is None
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        assert b'Reserved application body bytes (192 MiB cap).' in buf
        assert b'Shared reservations for large application bodies, JSON parsing' in buf
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),body=metric('request_body_bytes'),
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        status,cfg=get('/v1/config')
        assert status==200
        row['jobs']=json.loads(cfg)['responses_background']
        row['objects']=json.loads(cfg)['application_state_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    result.update(mode=out.parent.name,wire={})
    def request(name,path,raw=None,retry=None,tenant='alpha',stored=None,method=None):
        assert len(result['requests'])<18 and name not in result['wire']
        method=method or ('GET' if raw is None else 'POST')
        headers={'authorization':'Bearer '+keys[tenant], 'content-type':'application/json'}
        if stored is not None:
            headers['idempotency-key']=stored
        if retry is not None:
            assert retry in ('0','1','2')
            headers['x-stainless-retry-count']=retry
        time.sleep(.055)
        with closing(HTTPSConnection('127.0.0.1',port,timeout=50,context=context)) as c:
            c.request(method,path,raw.encode() if raw is not None else None,headers)
            resp=c.getresponse()
            data=resp.read(1<<20).decode()
            h={k.lower():v for k,v in resp.getheaders() if k.lower() in
               ('content-type','x-should-retry','retry-after','x-request-id')}
            event=dict(name=name,path=path,method=method,tenant=tenant,retry=retry,
                       status=resp.status,headers=h,body=raw,stored=stored)
            result['requests'].append(event)
            result['wire'][name]=data
            record()
            return dict(status=resp.status,headers=h,body=data)
    def ask(name,path,body=None,status=200,**kw):
        r=request(name,path,json.dumps(body) if body is not None else None,**kw)
        assert r['status']==status,(name,r['status'],r['body'][:200])
        return json.loads(r['body'])
    from bridge import exchange
    result.update(answers={},sdk={},ids={})
    def unchanged(a,b):
        assert all(a[k]==b[k] for k in ('prompt','generated','optional','events','body')) and not b['body']
    def denied(r):
        assert r['status']==409 and r['headers']['x-should-retry']=='false' and 'retry-after' not in r['headers']
        assert r['headers']['content-type'].startswith('application/json')
        obj=json.loads(r['body'])
        assert obj['error']['code']=='stored_chat_outcome_unknown' and obj['error']['param']=='store'
        assert not set(obj).intersection({'choices','id','commit_unknown'})
    try:
        first=watch('baseline')
        path='/v1/chat/completions'
        discovery=ask('capabilities','/v1/capabilities')['application_state']
        assert len(discovery['stored_write_receipts']['post_paths'])==4
        assert discovery['stored_chat_creation_retry']['status']==409
        question='What is 6 times 7? Reply with just the number.'
        base=dict(model=model,messages=[dict(role='user',content=question)],temperature=0,seed=42,
                  max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),store=True,stream=False)
        explicit=dict(base,request_id='test-creation-json',cancel_token='a'*64)
        prior=first
        for label,sdk,body in [('json','python-3.55.1',explicit),('sse','node-7.47.0',dict(base,stream=True))]:
            seen={}
            def forward(index,raw):
                name=label+'-'+index
                reply=request(name,path,raw,index)
                row=watch(name)
                if index=='0':
                    assert reply['status']==200 and row['generated']>prior['generated']
                    seen.update(obs=row,original=reply['body'])
                else:
                    denied(reply)
                    unchanged(seen['obs'],row)
                return reply
            result['sdk'][label]=exchange(sdk,body,forward)
            if label=='json':
                obj=json.loads(seen['original'])
                key=obj['id']
                assert key==body['request_id'] and obj['choices'][0]['finish_reason']=='stop'
                answer=obj['choices'][0]['message']['content'].strip()
            else:
                data=[s[6:] for s in seen['original'].splitlines() if s.startswith('data: ')]
                assert data[-1]=='[DONE]' and data.count('[DONE]')==1
                chunks=[json.loads(s) for s in data[:-1]]
                key=chunks[0]['id']
                assert key and all('error' not in c and c['id']==key for c in chunks)
                choices=[item for c in chunks for item in c['choices']]
                assert [c['finish_reason'] for c in choices if c.get('finish_reason')]==['stop']
                answer=''.join(c['delta'].get('content') or '' for c in choices).strip()
            result['ids'][label]=key
            result['answers'][label]=answer
            detail=ask(label+'-detail',path+'/'+key)
            assert detail['id']==key and detail['choices'][0]['message']['content'].strip()==answer
            prior=seen['obs']
        denied(request('foreign-retry',path,json.dumps(explicit),'2',tenant='beta'))
        ask('foreign-get',path+'/'+explicit['request_id'],tenant='beta',status=404)
        denied(request('new-id-retry',path,json.dumps(dict(explicit,request_id='new-id')),'1'))
        ask('new-id-get',path+'/new-id',status=404)
        file=dict(type='file',file=dict(file_id='file_absent'))
        missing=dict(base,messages=[dict(role='user',content=[file,dict(type='text',text=question)])])
        denied(request('file-retry',path,json.dumps(missing),'1'))
        invalid=ask('bad-store',path,dict(base,store=1),retry='1',status=400)
        assert invalid['error']['param']=='store'
        duplicate=ask('duplicate',path,explicit,status=409)
        assert duplicate['error']['code']=='object_revision_conflict'
        before=watch('after-denials')
        unchanged(prior,before)
        ordinary=ask('ordinary',path,dict(base,store=False),retry='1')
        result['answers']['ordinary']=ordinary['choices'][0]['message']['content'].strip()
        assert ordinary['choices'][0]['finish_reason']=='stop'
        listing=ask('own-list',path)
        assert len(listing['data'])==2 and not listing['has_more']
        assert {r['id'] for r in listing['data']}==set(result['ids'].values())
        assert ask('foreign-list',path,tenant='beta')['data']==[]
        done=watch('complete')
        assert done['generated']>before['generated'] and counters()==events and not done['body']
        assert done['optional']==first['optional'] and done['limit']==initial
        assert result['answers']==dict(ordinary='42',json='42',sse='42')
        result['status']='PASS'
    finally:
        record()
    return result
