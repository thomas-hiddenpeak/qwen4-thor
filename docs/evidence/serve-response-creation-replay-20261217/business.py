"""Exercise SDK retries after lost Responses acknowledgements on a single private instance."""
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
        assert len(result['requests'])<24 and name not in result['wire']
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
    def idle(label):
        for i in range(36):
            row=watch(label)
            jobs=row['jobs']
            if (not any(jobs[k] for k in ('owned','queued','running','uncertain','input_bytes','input_reserved_bytes'))
                    and not row['body'] and row['optional']==first['optional']):
                return row
            time.sleep(.1)
        raise AssertionError(row)
    def unchanged(a,b):
        assert all(a[k]==b[k] for k in ('prompt','generated','optional','events','body')) and not b['body']
    def denied(r):
        assert r['status']==409 and r['headers']['x-should-retry']=='false' and 'retry-after' not in r['headers']
        assert r['headers']['content-type'].startswith('application/json')
        obj=json.loads(r['body'])
        assert obj['error']['code']=='response_creation_outcome_unknown'
        assert set(obj)=={'error'}
    def answer(obj):
        assert obj['status']=='completed'
        return ''.join(part['text'] for item in obj['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text').strip()
    def terminal(raw):
        lines=[json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: ')]
        assert lines[0]['type']=='response.created' and lines[-1]['type']=='response.completed'
        assert lines[0]['response']['id']==lines[-1]['response']['id']
        assert sum(x['type']=='response.completed' for x in lines)==1
        return lines[-1]['response']
    try:
        first=watch('baseline')
        path='/v1/responses'
        caps=ask('capabilities','/v1/capabilities')
        assert caps['responses']['creation_retry']['status']==409
        question='What is 17 plus 25? Reply with just the number.'
        base=dict(model=model,input=question,temperature=0,reasoning={'effort':'none'},max_output_tokens=32)
        prior=first
        for label,sdk,body in [('background','python-3.55.1',dict(base,stream=False,background=True)),
                              ('sse','node-7.47.0',dict(base,stream=True))]:
            seen={}
            def forward(index,raw,route):
                name=label+'-'+index
                reply=request(name,route,raw,index)
                if index=='0':
                    assert reply['status']==200,(name,reply['status'],reply['body'][:150])
                    if label=='sse':
                        original=terminal(reply['body'])
                    else:
                        original=json.loads(reply['body'])
                        for i in range(6):
                            if original['status']=='completed':break
                            assert original['status'] in ('queued','in_progress')
                            time.sleep(.35*(1+i))
                            original=ask('poll-'+str(i),path+'/'+original['id'])
                    result['answers'][label]=answer(original)
                    result['ids'][label]=original['id']
                    seen['obs']=idle(name)
                    assert seen['obs']['generated']>prior['generated']
                else:
                    denied(reply)
                    unchanged(seen['obs'],idle(name))
                return reply
            result['sdk'][label]=exchange(sdk,body,forward)
            key=result['ids'][label]
            detail=ask(label+'-detail',path+'/'+key)
            assert detail['id']==key and answer(detail)==result['answers'][label]
            prior=seen['obs']
        assert len(set(result['ids'].values()))==2
        ask('foreign',path+'/'+result['ids']['background'],status=404,tenant='beta')
        denied(request('ephemeral',path+'?beta=true',json.dumps(dict(base,store=False,background=True)),'1'))
        denied(request('conversation',path,json.dumps(dict(base,store=False,conversation='conv_missing')),'1'))
        denied(request('tool',path,json.dumps(dict(base,store=False,tools=[dict(type='web_search')])),'2'))
        denied(request('null',path+'?%62eta=tr%75e',json.dumps(dict(base,store=None)),'1'))
        invalid=ask('bad-store',path,dict(base,store=1),retry='1',status=400)
        assert invalid['error']['param']=='store'
        count=ask('count',path+'/input_tokens',dict(model=model,input=question),retry='1')
        assert count['input_tokens']>0
        chat=ask('chat','/v1/chat/completions',dict(model=model,messages=[dict(role='user',content=question)],store=True),
                 retry='1',status=409)
        assert chat['error']['code']=='stored_chat_outcome_unknown'
        before=idle('after-denials')
        unchanged(prior,before)
        ordinary=ask('stateless',path,dict(base,store=False),retry='1')
        result['answers']['stateless']=answer(ordinary)
        done=idle('complete')
        assert done['generated']>before['generated'] and counters()==events and done['limit']==initial
        assert result['answers']==dict(stateless='42',background='42',sse='42')
        result['status']='PASS'
    finally:
        record()
    return result
