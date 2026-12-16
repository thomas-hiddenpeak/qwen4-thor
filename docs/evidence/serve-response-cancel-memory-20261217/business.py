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
        assert len(result['requests'])<14
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            method='GET' if payload is None else 'POST'
            conn.request(method,path,payload,{'Authorization':'Bearer '+keys[tenant],
                                              'Content-Type':'application/json'})
            response=conn.getresponse()
            raw=response.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                                           status=response.status,bytes=len(payload or b''),
                                           retry=response.getheader('x-should-retry')))
            record()
            assert response.status==expected,(name,response.status,raw[:260])
            if response.getheader("Content-Type","").startswith("text/event-stream"):
                assert response.status==200
                return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b"data: ")]
            return json.loads(raw)
    def idle(label):
        end=time.monotonic()+12
        for i in range(120):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or jobs['uncertain'] or jobs['running'] or jobs['queued'] or r['body'] or r['active'] or
                    jobs['input_bytes'] or jobs['input_reserved_bytes'] or
                    r['optional']!=first['optional']):
                return jobs
            if time.monotonic()>end:break
            time.sleep(.1)
        raise AssertionError(r)
    fixture=Path(__file__).resolve().parent/'after-data/request.json'
    dense=json.loads(fixture.read_bytes())
    dense.update(model=model,temperature=0,max_output_tokens=32)
    path='/v1/responses'
    def create(name,tenant,payload):
        raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
        (out/(name+'.json')).write_bytes(raw)
        return ask(name,tenant,path,200,raw)
    def output(reply):
        return ''.join(part['text'] for item in reply['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text').strip()
    def wire(name):return (out/(name+'.wire')).read_bytes()
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        def cancel(name, url, expected=200, tenant='alpha'):
            value=ask(name,tenant,url+'/cancel',expected,b'')
            if expected==503:
                assert set(value)=={'error'} and value['error']['code']=='response_read_memory_exhausted'
                assert result['requests'][-1]['retry']=='false'
                assert url.split('/')[-1].encode() not in wire(name) and b'lookup' not in wire(name)
            return value
        def limited(label):
            set_limit((memory('current')+1200*MIB+4095)&~4095)
            r=watch(label)
            assert 550*MIB<r['headroom']<r['optional']
        def tokens():
            return tuple(result['observations'][-1][k] for k in ('prompt','generated'))
        accepted=create('create','alpha',dense)
        cid=accepted['id']
        url=path+'/'+cid
        idle('loaded')
        snapshot=ask('get','alpha',url,200)
        assert snapshot['status']=='completed' and snapshot['id']==cid
        prior=tokens()
        ordinary=cancel('settled',url)
        assert ordinary['status']=='completed' and ordinary['id']==cid
        limited('settled-limited')
        cancel('settled-denied',url,503)
        foreign=cancel('foreign',url,404,'beta')
        assert set(foreign)=={'error'}
        idle('settled-rejected')
        assert tokens()==prior
        set_limit(initial)
        assert ask('get-again','alpha',url,200)==snapshot
        assert wire('get')==wire('get-again')
        # Cancel a different job while it is still owned, before rendering its
        # terminal response. No new generation can be requested by a retry.
        text='Count from 1 to 500 inclusive. Write out every number on its own line.'
        working=create('active','alpha',dict(dense,input=text,max_output_tokens=512))
        assert working['status'] in ('queued','in_progress')
        aid=working['id']
        assert aid!=cid
        active_url=path+'/'+aid
        for i in range(30):
            observation=watch('worker')
            if observation['jobs']['running']==1:break
            time.sleep(.02)
        assert observation['jobs']['running']==1 and observation['jobs']['owned']==1
        limited('active-limited')
        cancel('active-denied',active_url,503)
        idle('cancelled')
        tiny=dict(model=model,reasoning={'effort':'none'},max_output_tokens=32,temperature=0,store=False)
        peer=create('online','beta',dict(tiny,input='What is 17 plus 25? Reply with just the number.'))
        idle('survived')
        assert peer['status']=='completed'
        other=tokens()
        set_limit(initial)
        stored=ask('cancelled-get','alpha',active_url,200)
        assert stored['status']=='cancelled' and stored['id']==aid
        terminal=cancel('cancelled-again',active_url)
        assert terminal['id']==aid and terminal['status']=='cancelled'
        assert cancel('settled-again',url)==ordinary
        assert wire('settled')==wire('settled-again')
        idle('complete')
        assert tokens()==other and len(result['requests'])==12
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
            assert row['events']==events
        assert counters()==events and memory('high')==initial
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS',ids=[cid,aid],
                      answers=dict(create=output(snapshot),online=output(peer)))
        assert result['answers']=={'create':'42','online':'42'},result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
