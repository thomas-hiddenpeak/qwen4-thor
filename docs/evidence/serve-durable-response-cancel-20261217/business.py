"""Two TLS clients, one managed backend, and a temporary private memory.high."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import hashlib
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
        assert len(result['requests'])<10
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
    path='/v1/responses'
    def create(name,tenant,payload):
        raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
        (out/(name+'.json')).write_bytes(raw)
        return ask(name,tenant,path,200,raw)
    def output(reply):
        return ''.join(part['text'] for item in reply['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text')
    def live_prefix():
        text=('Count from 1 to 500. Write every number on its own line. Begin immediately.'
              +' '*32768+'Begin at 1 and continue through 500.')
        payload=dict(model=model,input=text,background=True,store=True,stream=True,
                     stream_options=dict(include_obfuscation=False),temperature=0,
                     max_output_tokens=512,reasoning=dict(effort='none'))
        raw=json.dumps(payload,separators=(',',':')).encode()
        (out/'active.json').write_bytes(raw)
        events_seen=[]
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            conn.request('POST',path,raw,{'Authorization':'Bearer '+keys['alpha'],
                                         'Content-Type':'application/json'})
            with closing(conn.getresponse()) as response:
                result['requests'].append(dict(name='active',tenant='alpha',method='POST',path=path,
                     status=response.status,bytes=len(raw),retry=response.getheader('x-should-retry')))
                record()
                assert response.status==200 and response.getheader('Content-Type','').startswith('text/event-stream'),(response.status,response.read(300))
                with (out/'active.wire').open('xb') as wire:
                    for _ in range(192):
                        line=response.readline(1<<18)
                        if not line:break
                        wire.write(line)
                        if not line.startswith(b'data: '):continue
                        frame=json.loads(line[6:])
                        assert frame['sequence_number']==len(events_seen)
                        events_seen.append(frame)
                        if frame['type']=='response.output_text.delta' and frame['delta']:
                            assert events_seen[0]['type']=='response.created'
                            return events_seen
        raise AssertionError('No committed output before disconnect')
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        prefix=live_prefix()
        aid=prefix[0]['response']['id']
        url=path+'/'+aid
        assert set(ask('foreign','beta',url+'/cancel',404,b''))=={'error'}
        time.sleep(.13)
        worker=watch('worker')
        assert worker['jobs']['running']==worker['jobs']['owned']==1
        assert worker['jobs']['input_bytes']>32768
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        pending=ask('cancel','alpha',url+'/cancel',503,b'')
        assert pending['error']['code']=='response_cancel_pending'
        assert result['requests'][-1]['retry']=='false' and aid not in str(pending)
        declined=ask('limited-get','alpha',url,503)
        assert declined['error']['code']=='object_reply_memory_exhausted'
        drained=watch('drained')
        assert drained['jobs']['owned']==0 and not any(drained['jobs'][k] for k in (
            'input_bytes','input_reserved_bytes','queued','running'))
        assert drained['optional']==first['optional'] and not drained['body']
        assert 550*MIB<drained['headroom']<drained['optional']
        # Inspect the already committed private checkpoint before relieving
        # pressure. Never use this path to retrieve an application response.
        owner=hashlib.sha256(b'client:alpha').hexdigest()
        checkpoint=out/'objects'/(owner+'.response.'+aid+'.json')
        committed=checkpoint.read_bytes()
        envelope=json.loads(committed)
        row=envelope['record']
        assert envelope['sha256']==hashlib.sha256(json.dumps(row,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        assert row['id']==aid and row['owner']==owner and row['revision']>=3
        data=row['data']
        assert data['response']['status']=='cancelled' and data['response']['id']==aid
        assert not {'terminal_reserve','shell_authority'} & data.keys()
        assert data['response']['usage']['output_tokens']==drained['generated']
        result['checkpoint']=dict(sha256=hashlib.sha256(committed).hexdigest(),revision=row['revision'],
              bytes=len(committed),status=data['response']['status'],usage=data['response']['usage'],
              limit=memory('high'),events=len(data['events']),before_relief=True)
        assert len(committed)>65536 and memory('high')==drained['limit']
        tiny=dict(model=model,reasoning={'effort':'none'},max_output_tokens=32,temperature=0,store=False,
                  input='What is 17 plus 25? Reply with just the number.')
        peer=create('online','beta',tiny)
        survived=watch('survived')
        assert peer['status']=='completed' and survived['jobs']['owned']==0
        assert 550*MIB<survived['headroom']<survived['optional']
        set_limit(initial)
        restored=watch('restored')
        assert not restored['jobs']['owned'] and checkpoint.read_bytes()==committed
        stored=ask('stored','alpha',url,200)
        assert stored['status']=='cancelled' and stored['id']==aid and stored['error'] is None
        assert stored['usage']['output_tokens']>0 and stored['usage']['input_tokens']>0
        replay=ask('replay','alpha',url+'?stream=true&include_obfuscation=false',200)
        assert replay[:len(prefix)]==prefix
        assert [r['sequence_number'] for r in replay]==list(range(len(replay)))
        assert all(r['type'] not in ('response.failed','response.completed','response.cancelled') for r in replay)
        assert output(stored)==''.join(r['delta'] for r in replay if r['type']=='response.output_text.delta')
        assert ask('again','alpha',url+'/cancel',200,b'')['status']=='cancelled'
        assert ask('get-again','alpha',url,200)==stored
        assert (out/'stored.wire').read_bytes()==(out/'get-again.wire').read_bytes()
        assert ask('other-get','beta',url,404)['error']
        final=watch('complete')
        assert not final['jobs']['owned'] and final['optional']==first['optional'] and not final['body']
        assert all(final[k]==survived[k] for k in ('prompt','generated'))
        assert checkpoint.read_bytes()==committed
        assert result['checkpoint']['usage']==stored['usage'] and len(replay)==result['checkpoint']['events']
        result['checkpoint']['unchanged']=True
        assert final['generated']>drained['generated']>0
        assert len(result['requests'])==10
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
            assert row['events']==events
        assert counters()==events and memory('high')==initial
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS',ids=[aid],
                      answers=dict(online=output(peer).strip(),retained=output(stored)))
        assert result['answers']['online']=='42' and result['answers']['retained'],result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
