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
        assert len(result['requests'])<30 and name not in result['wire']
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
    def denied(r, code='stored_write_outcome_unknown'):
        assert r['status']==409 and r['headers']['x-should-retry']=='false' and 'retry-after' not in r['headers']
        assert r['headers']['content-type'].startswith('application/json')
        obj=json.loads(r['body'])
        assert obj['error']['code']==code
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
        assert caps['responses']['creation_receipt']['lookup_field']=='q4t_replay_only'
        assert caps['responses']['creation_receipt']['retention_seconds']==86400
        question='What is 17 plus 25? Reply with just the number.'
        base=dict(model=model,input=question,temperature=0,reasoning={'effort':'none'},max_output_tokens=32)
        prior=first
        for label,sdk,body in [('background','python-3.55.1',dict(base,stream=False,background=True)),
                              ('sse','node-7.47.0',dict(base,stream=True,stream_options={'include_obfuscation':False}))]:
            seen={}
            def forward(index,raw,route,receipt):
                name=label+'-'+index
                reply=request(name,route,raw,index,stored=receipt)
                assert reply['status']==200,(name,reply['status'],reply['body'][:190])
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
                    again=terminal(reply['body']) if label=='sse' else json.loads(reply['body'])
                    assert again['id']==result['ids'][label] and answer(again)==result['answers'][label]
                    unchanged(seen['obs'],idle(name))
                return reply
            result['sdk'][label]=exchange(sdk,body,forward)
            key=result['ids'][label]
            detail=ask(label+'-detail',path+'/'+key)
            assert detail['id']==key and answer(detail)==result['answers'][label]
            assert result['sdk'][label]['id']==key
            again=request(label+'-explicit',path,json.dumps(dict(body,q4t_replay_only=True)),stored='receipt-'+sdk.split('-')[0])
            assert again['status']==200
            obj=terminal(again['body']) if label=='sse' else json.loads(again['body'])
            assert obj['id']==key and answer(obj)==result['answers'][label]
            unchanged(seen['obs'],idle(label+'-recovered'))
            prior=seen['obs']
        assert len(set(result['ids'].values()))==2
        ask('foreign',path+'/'+result['ids']['background'],status=404,tenant='beta')
        bg=dict(base,stream=False,background=True)
        key='receipt-python'
        lookup=dict(bg,q4t_replay_only=True)
        denied(request('other-client',path,json.dumps(lookup),stored=key,tenant='beta'))
        denied(request('missing',path,json.dumps(lookup),stored='absent'))
        denied(request('marked-missing',path+'?beta=true',json.dumps(bg),'1',stored='absent'))
        denied(request('change',path,json.dumps(dict(bg,input='Changed')),'1',stored=key),'idempotency_key_conflict')
        denied(request('cross-target','/v1/conversations',json.dumps({}),stored=key),'idempotency_key_conflict')
        denied(request('unkeyed',path,json.dumps(bg),'1'),'response_creation_outcome_unknown')
        one=ask('unmarked',path,bg,stored=key)
        assert one['id']==result['ids']['background'] and answer(one)=='42'
        for name,data,field,token in [
                ('stripped',lookup,'q4t_replay_only',None),
                ('false',dict(bg,q4t_replay_only=False),'q4t_replay_only',key),
                ('no-store',dict(base,store=False),'store','private')]:
            failure=ask(name,path,data,stored=token,status=400)
            assert failure['error']['param']==field,(name,failure)
        original=result['ids']['background']
        deleted=ask('remove',path+'/'+original,method='DELETE')
        assert deleted['deleted'] and deleted['id']==original
        ask('removed-lookup',path,lookup,stored=key,status=404)
        ask('removed-post',path,bg,stored=key,status=404)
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
