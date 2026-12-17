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
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),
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
    def ask(name,tenant,path,expected,data=None):
        assert len(result['requests'])<12
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if data is not None:
            body=json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']='application/json'
            (out/(name+'.request')).write_bytes(body)
        method='GET' if body is None else 'POST'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=reply.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,bytes=len(body or b'')))
            record()
            assert reply.status==expected,(name,reply.status,raw[:250])
            value=json.loads(raw)
            if expected in (503,404):
                assert set(value)=={'error'}
                assert value['error']['code']==('object_reply_memory_exhausted' if expected==503 else 'object_not_found')
            return value
    def idle(label):
        for i in range(70):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or jobs['input_bytes'] or
                    jobs['input_reserved_bytes'] or r['optional']!=first['optional']):
                return r
            time.sleep(.08)
        raise AssertionError(r)
    root='/v1/conversations'
    parts=[dict(type='input_text',text='evidence') for _ in range(600)]
    dense=dict(items=[dict(role='user',content=parts)])
    small=dict(items=[dict(role='user',content='q4t note')])
    text='What is 17 + 25? Reply with just the number.'
    chat=dict(model=model,messages=[dict(role='user',content=text)],temperature=0,
              seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        row=ask('create','alpha',root,200,dense)
        path=root+'/'+row['id']
        items=path+'/items'
        original=ask('original','alpha',items,200)
        assert len(original['data'])==1 and original['data'][0]['content']==parts
        saved=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        ask('metadata','alpha',path,503)
        ask('list','alpha',items,503)
        ask('append','alpha',items,503,small)
        ask('foreign','beta',items,404)
        guarded=idle('guarded')
        assert guarded['headroom']<guarded['optional']
        assert (saved['prompt'],saved['generated'])==(guarded['prompt'],guarded['generated'])
        other=ask('small','beta',root,200,small)
        assert other['id']!=row['id']
        page=ask('read','beta',root+'/'+other['id']+'/items',200)
        assert len(page['data'])==1 and 'q4t note' in json.dumps(page)
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['answers']={'online':choice['message']['content'].strip()}
        online=idle('online')
        assert online['generated']>guarded['generated']
        set_limit(initial)
        restored=ask('recovered','alpha',items,200)
        assert restored==original
        added=ask('retry','alpha',items,200,small)
        final=ask('final','alpha',items,200)
        assert not final['has_more'] and len(final['data'])==2 and len(added['data'])==1
        assert all(final['data'].count(x)==1 for x in [*original['data'],*added['data']])
        assert original['data'][0]['id']!=added['data'][0]['id']
        last=idle('complete')
        assert last['generated']==online['generated'] and len(result['requests'])==12
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']=={'online':'42'} and choice['finish_reason']=='stop'
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
