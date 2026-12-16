"""Two TLS clients, one managed backend, and a temporary private memory.high."""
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
    def ask(name,tenant,path,expected,payload=None):
        assert len(result["requests"]) < 20
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            method='GET' if payload is None else 'POST'
            conn.request(method,path,payload,{'Authorization':'Bearer '+keys[tenant],
                                              'Content-Type':'application/json'})
            response=conn.getresponse()
            raw=response.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                                           status=response.status,bytes=len(payload or b'')))
            record()
            assert response.status==expected,(name,response.status,raw[:260])
            return json.loads(raw)
    def idle(label):
        end=time.monotonic()+5
        for i in range(100):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or
                    jobs['input_bytes'] or jobs['input_reserved_bytes'] or
                    r['optional']!=first['optional']):
                return jobs
            if time.monotonic()>end:break
            time.sleep(.06)
        raise AssertionError(r)
    path='/v1/chat/completions'
    def generate(name,tenant,question,**params):
        req=dict(model=model,messages=[dict(role='user',content=question)],
                 temperature=0,seed=42,max_tokens=32,stream=False,
                 chat_template_kwargs=dict(enable_thinking=False),**params)
        payload=json.dumps(req).encode()
        (out/(name+'.json')).write_bytes(payload)
        response=ask(name,tenant,path,200,payload)
        choice=response['choices'][0]
        result.setdefault('answers',{})[name]=choice['message']['content'].strip()
        record()
        assert choice['finish_reason']=='stop'
        return response
    def post(name, endpoint, request):
        data=json.dumps(request,ensure_ascii=False,separators=(',',':')).encode()
        (out/(name+'.json')).write_bytes(data)
        return ask(name,'alpha',endpoint,200,data)
    def wire(name):
        return (out/(name+'.wire')).read_bytes()
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        before=dict(project='q4t',phase='before')
        after=dict(project='q4t',phase='after')
        patch=json.dumps(dict(metadata=after),separators=(',',':')).encode()
        (out/'patch.json').write_bytes(patch)
        detailed=generate('detailed','alpha',
            'Repeat the following line verbatim without commentary or punctuation.\n1 2 3 4 5 6',
            store=True,logprobs=True,top_logprobs=20,metadata=before)
        chat=path+'/'+detailed['id']
        stored=ask('chat_original','alpha',chat,200)
        assert stored['metadata']==before and stored['choices']==detailed['choices']
        assert all(len(t['top_logprobs'])==20 for t in stored['choices'][0]['logprobs']['content'])
        ask('messages','alpha',chat+'/messages',200)
        history=[dict(role='user',content='Current project record'),
                 dict(role='user',content=[dict(type='input_text',text='x ')]*175),
                 dict(role='user',content='The registered q4t deployment revision is 792.')]
        made=post('create','/v1/conversations',dict(items=history,metadata=before))
        conv='/v1/conversations/'+made['id']
        items=ask('items','alpha',conv+'/items',200)
        assert len(items['data'])==3 and len(items['data'][1]['content'])==175
        tiny=post('small','/v1/conversations',dict(metadata=before))
        assert made['metadata']==tiny['metadata']==before
        idle('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert low['headroom']<low['optional']
        for label,route in [('chat',chat),('conversation',conv)]:
            rejected=ask(label+'_denied','alpha',route,503,patch)
            assert rejected['error']['code']=='stored_metadata_memory_exhausted'
            assert not set(rejected).intersection({'id','choices','data','metadata','commit_unknown'})
            assert 'error' in ask(label+'_foreign','beta',route,404,patch)
        idle('denied')
        revised=ask('small_updated','alpha','/v1/conversations/'+tiny['id'],200,patch)
        assert revised==dict(tiny,metadata=after)
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        idle('continued')
        set_limit(initial)
        for label,route,old in [('chat',chat,stored),('conversation',conv,made)]:
            assert ask(label+'_unchanged','alpha',route,200)==old
            assert ask(label+'_accepted','alpha',route,200,patch)==dict(old,metadata=after)
            assert ask(label+'_persisted','alpha',route,200)==dict(old,metadata=after)
        for label,route in [('messages',chat+'/messages'),('items',conv+'/items')]:
            ask(label+'_again','alpha',route,200)
            assert wire(label)==wire(label+'_again')
        idle('complete')
        assert len(result['requests'])==20
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']==dict(detailed='1 2 3 4 5 6',online='43'),result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
