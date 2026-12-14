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
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    def ask(name,tenant,path,expected,payload=None):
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
    text='What is 17 + 25? Reply with just the number.'
    response=json.dumps(dict(model=model,background=True,store=True,input=text,
                             temperature=0,reasoning=dict(effort='none'),max_output_tokens=64)).encode()
    chat=json.dumps(dict(model=model,messages=[dict(role='user',content=text)],
                         temperature=0,seed=42,max_tokens=32,
                         chat_template_kwargs=dict(enable_thinking=False),stream=False)).encode()
    (out/'create.json').write_bytes(response)
    (out/'chat.json').write_bytes(chat)
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        assert not first['jobs']['input_memory_rejections'] and not first['jobs']['owned']
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert low['headroom']<low['optional']
        denied=ask('denied','alpha','/v1/responses',503,response)
        result['rejection']=denied['error']['code']
        assert result['rejection']=='background_input_memory_exhausted' and not denied.get('id'),denied
        assert idle('rejected')['input_memory_rejections']==1
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['arithmetic']=choice['message']['content'].strip()
        assert result['arithmetic']=='42' and choice['finish_reason']=='stop',choice
        idle('survived')
        set_limit(initial)
        watch('restored')
        accepted=ask('admitted','alpha','/v1/responses',200,response)
        busy=watch('owned')
        jobs=busy['jobs']
        assert accepted['background'] and accepted['status'] in ('queued','in_progress')
        assert jobs['owned']==1 and jobs['input_reserved_bytes']>jobs['input_bytes']>0,jobs
        assert busy['optional']>=first['optional']+jobs['input_reserved_bytes'],busy
        path='/v1/responses/'+accepted['id']
        denied_read=ask('foreign','beta',path,404)
        assert 'error' in denied_read and not denied_read.get('output')
        for i in range(30):
            value=ask('read-%02d'%i,'alpha',path,200)
            assert value['id']==accepted['id']
            if value['status']=='completed':break
            assert value['status'] in ('queued','in_progress'),value
            time.sleep(.25)
        assert value['status']=='completed'
        result['answer']=''.join(p['text'] for o in value['output'] if o['type']=='message'
                                 for p in o['content'] if p['type']=='output_text').strip()
        assert result['answer']=='42',value
        assert idle('complete')['input_memory_rejections']==1
        assert counters()==events
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
