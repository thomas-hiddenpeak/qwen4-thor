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
    def ask(name,tenant,path,expected,payload=None):
        assert len(result["requests"])<10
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
    import sys,io
    repo=Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(repo/'tools/examples'))
    from chat_client import read_json, append_final, restore_stored_messages
    path='/v1/chat/completions'
    def request(messages,store=False):
        return json.dumps(dict(model=model,messages=messages,store=store,
                              temperature=0,seed=42,max_tokens=32,
                              chat_template_kwargs=dict(enable_thinking=False),stream=False)).encode()
    question=dict(role='user',content='What is 17 + 25? Reply with just the number.')
    parts=[dict(type='text',text=' ')]*174+[dict(type='text',text=question['content'])]
    original=[dict(role='system',content='Answer arithmetic questions with just the number.'),
              dict(role='user',content=parts)]
    create=request(original,True)
    chat=request([question])
    def generated(name,tenant,payload):
        (out/(name+'.json')).write_bytes(payload)
        value=ask(name,tenant,path,200,payload)
        result.setdefault('answers',{})[name]=value['choices'][0]['message']['content'].strip()
        record()
        assert value['choices'][0]['finish_reason']=='stop'
        return value
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        created=generated('create','alpha',create)
        cid=created['id']
        items=path+'/'+cid+'/messages'
        first_page=items+'?order=asc&limit=1'
        full_page=items+'?order=asc&limit=100'
        baseline=ask('baseline','alpha',full_page,200)
        assert len((out/'baseline.wire').read_bytes())<65536
        assert restore_stored_messages(cid,[baseline],expected_count=2)==original
        idle('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        denied=ask('denied','alpha',full_page,503)
        result['rejection']=denied['error']['code']
        assert result['rejection']=='chat_page_memory_exhausted' and 'data' not in denied
        idle('rejected')
        foreign=ask('foreign','beta',full_page,404)
        assert 'error' in foreign and 'data' not in foreign
        small=ask('small','alpha',first_page,200)
        assert len(small['data'])==1 and small['has_more'] and small['data'][0]['content']==original[0]['content']
        stored=ask('completion','alpha',path+'/'+cid,200)
        assert stored['id']==cid and stored['choices']==created['choices']
        generated('online','beta',chat)
        idle('survived')
        set_limit(initial)
        retried=ask('retry','alpha',full_page,200)
        assert retried==baseline and (out/'baseline.wire').read_bytes()==(out/'retry.wire').read_bytes()
        rest=ask('next','alpha',full_page+'&after='+small['last_id'],200)
        restored=restore_stored_messages(cid,[small,rest],expected_count=2)
        assert restored==original
        reply=read_json(io.BytesIO((out/'create.wire').read_bytes()))
        following=append_final(restored,reply)
        following.append(dict(role='user',content='Add 1 to your last numerical answer. Reply with just the number.'))
        generated('followup','alpha',request(following))
        idle('complete')
        assert len(result['requests'])==10
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']=={'create':'42','online':'42','followup':'43'},result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
