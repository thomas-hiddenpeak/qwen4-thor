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
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        detailed=generate('detailed','alpha',
            'Repeat the following line verbatim without commentary or punctuation.\n1 2 3 4 5 6',
            store=True,logprobs=True,top_logprobs=20)
        detail_path=path+'/'+detailed['id']
        logprobs=detailed['choices'][0]['logprobs']['content']
        assert logprobs and all(len(t['top_logprobs'])==20 for t in logprobs)
        light=generate('light','alpha','What is 17 + 25? Reply with just the number.',store=True)
        light_path=path+'/'+light['id']
        list_path=path+'?order=asc&limit=2'
        stored=ask('stored','alpha',detail_path,200)
        assert stored['choices']==detailed['choices']
        full=ask('full','alpha',list_path,200)
        assert len(full['data'])==2 and not full['has_more']
        assert {r['id'] for r in full['data']}=={light['id'],detailed['id']}
        assert stored in full['data']
        idle('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert low['headroom']<low['optional']
        for name,route in [('detail_denied',detail_path),('list_denied',list_path)]:
            denied=ask(name,'alpha',route,503)
            assert denied['error']['code']=='chat_page_memory_exhausted'
            assert 'data' not in denied and 'choices' not in denied
        idle('rejected')
        assert 'error' in ask('foreign','beta',detail_path,404)
        assert not ask('foreign_list','beta',list_path,200)['data']
        small=ask('small','alpha',light_path,200)
        assert small['choices']==light['choices']
        assert not ask('filtered','alpha',path+'?model=other',200)['data']
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        idle('continued')
        set_limit(initial)
        for name,route in [('stored',detail_path),('full',list_path)]:
            ask(name+'_retry','alpha',route,200)
            assert (out/(name+'.wire')).read_bytes()==(out/(name+'_retry.wire')).read_bytes()
        idle('complete')
        assert len(result['requests'])==13
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']==dict(detailed='1 2 3 4 5 6',light='42',online='43'),result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
