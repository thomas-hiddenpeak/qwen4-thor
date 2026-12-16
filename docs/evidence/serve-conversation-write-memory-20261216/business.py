"""Drop replies after the authenticated TLS round trip, then verify durable state."""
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
    def set_limit(value):
        assert value>=memory('current')+550*MIB
        raw=(str(value)+'\n').encode()
        os.lseek(limitfd,0,0)
        assert os.write(limitfd,raw)==len(raw) and memory('high')==value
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
                 started=metric('structured_workers_started_total'),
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
    def generate(label,tenant,question,**kwargs):
        r=ask(label,'/v1/chat/completions',dict(model=model,messages=[dict(role='user',content=question)],
              temperature=0,seed=42,max_tokens=32,stream=False,chat_template_kwargs=dict(enable_thinking=False),
              **kwargs),tenant=tenant)
        assert r['choices'][0]['finish_reason']=='stop'
        result.setdefault('answers',{})[label]=r['choices'][0]['message']['content'].strip()
        return r
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        generate('chat','alpha','What is 6 times 7? Reply with just the number.',store=False)
        root='/v1/conversations'
        body=dict(items=[dict(role='user',content='Current project record'),
                  dict(role='user',content=[dict(type='input_text',text='x ')]*175),
                  dict(role='user',content='The registered q4t deployment revision is 792.')])
        assert len(json.dumps(body))<65536
        base=ask('original',root,body,stored='original')
        path=root+'/'+base['id']+'/items'
        original=ask('original-list',path+'?order=asc')
        assert len(original['data'])==3 and len(original['data'][1]['content'])==175
        item=path+'/'+original['data'][0]['id']
        small=dict(items=[dict(role='user',content='small')])
        compact=dict(items=small['items']+[dict(type='compaction_trigger')])
        tiny=ask('small',root,dict(metadata={'project':'q4t'}))
        tiny_path=root+'/'+tiny['id']+'/items'
        watch('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        denied=[('create',root,body),('append',path,small),('remove',item,None),
                ('compact',path,compact)]
        for label,route,payload in denied:
            delete=payload is None
            key=None if delete else 'guard-'+label
            obj=ask(label+'-denied',route,payload,status=503,stored=key,
                    method='DELETE' if delete else 'POST')
            assert obj['error']['code']=='conversation_write_memory_exhausted',obj['error']
            assert not set(obj).intersection({'commit_unknown','data','metadata','id'})
            if not delete:assert result['requests'][-1]['headers']['x-should-retry']=='false'
        ask('foreign',path,small,status=404,tenant='beta')
        ask('absent',path+'/item_missing',status=404,method='DELETE')
        assert ask('replay',root,body,stored='original',retry='1')==base
        appended=ask('tiny-write',tiny_path,small,stored='small-write')
        assert len(appended['data'])==1
        assert ask('tiny-read',tiny_path)==appended
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        assert watch('continued')['optional']==first['optional']
        set_limit(initial)
        assert ask('unchanged',path+'?order=asc')==original
        new=ask('create',root,body,stored='guard-create')
        assert new['id']!=base['id']
        added=ask('append',path,small,stored='guard-append')
        assert len(added['data'])==1
        assert ask('again',path,small,stored='guard-append',retry='1')==added
        assert ask('remove',item,method='DELETE')==base
        final=ask('final',path+'?order=asc')
        assert final['data']==original['data'][1:]+added['data'] and not final['has_more']
        done=watch('complete')
        assert counters()==events and not done['body'] and done['optional']==first['optional']
        assert result['answers']==dict(chat='42',online='43')
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
