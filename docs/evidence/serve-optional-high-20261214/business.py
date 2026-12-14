"""Two TLS clients, one managed backend, and a temporary private memory.high."""
import hashlib, math, struct
from contextlib import closing, contextmanager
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
    def chat(label):
        body=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                  temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
        (out/(label+'.json')).write_text(json.dumps(body))
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            conn.request('POST','/v1/chat/completions',json.dumps(body),
                         {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
            answer=conn.getresponse()
            wire=answer.read(1<<20)
            (out/(label+'.wire')).write_bytes(wire)
            assert answer.status==200
            reply=json.loads(wire)['choices'][0]
            assert reply['message']['content'].strip()=='42' and reply['finish_reason']=='stop'
            result[label]=dict(status=200,answer='42',tenant='alpha')
            record()
    def health(label):
        status,raw=get('/v1/config')
        assert status==200
        state=json.loads(raw)['native_embedding_health']
        if label:
            result.setdefault('embedding_health',{})[label]=state
            record()
        return state
    request=dict(model='qwen3-embedding-0.6b',input='!',encoding_format='float')
    (out/'embedding.json').write_text(json.dumps(request))
    def embed(label):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=85,context=context)) as conn:
            conn.request('POST','/v1/embeddings',json.dumps(request),
                         {'Authorization':'Bearer '+keys['beta'],'Content-Type':'application/json'})
            response=conn.getresponse()
            wire=response.read(1<<20)
            (out/(label+'.wire')).write_bytes(wire)
            return response.status,json.loads(wire)
    def quality(response):
        assert response['model']==request['model'] and len(response['data'])==1
        row=response['data'][0]
        x=row['embedding']
        usage=response['usage']
        assert usage['total_tokens']==usage['prompt_tokens']>0 and row['index']==0
        assert len(x)==1024 and all(map(math.isfinite,x))
        norm2=math.fsum(v*v for v in x)
        assert abs(norm2-1)<2e-6
        data=Path('/home/rm01/models/dev/qwen4-thor/.q4t-work/native-embedding-20261111/numerical-02/reference/case-1/last.bf16').read_bytes()
        values=[struct.unpack('<f',struct.pack('<I',v<<16))[0] for v in struct.unpack('<1024H',data)]
        norm=math.sqrt(math.fsum(v*v for v in values))
        expected=[v/norm for v in values]
        cosine=math.fsum(a*b for a,b in zip(x,expected))
        maximum=max(abs(a-b) for a,b in zip(x,expected))
        result['quality']=dict(cosine=cosine,maximum=maximum,norm2=norm2,
                dimensions=len(x),reference_sha256=hashlib.sha256(data).hexdigest())
        record()
        assert cosine>=.999 and maximum<=.005
    schema=dict(type='object',properties=dict(answer=dict(type='integer')),
                required=['answer'],additionalProperties=False)
    body=dict(model=model,temperature=0,seed=42,max_tokens=60,stream=False,
              chat_template_kwargs=dict(enable_thinking=False),
              messages=[dict(role='user',content='What is 17 + 25? Reply with a JSON object with only the integer key "answer".')],
              response_format=dict(type='json_schema',json_schema=dict(
                  name='calculation',strict=True,schema=schema)))
    (out/'structured.json').write_text(json.dumps(body))
    def structured(label):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=55,context=context)) as conn:
            conn.request('POST','/v1/chat/completions',json.dumps(body),
                         {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
            answer=conn.getresponse()
            wire=answer.read(1<<20)
            (out/(label+'.wire')).write_bytes(wire)
            result[label]=answer.status
            record()
            return answer.status,json.loads(wire)
    def watch(label):
        check()
        assert ingress.poll() is None
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),
                 started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    try:
        assert not health('initial')['load_attempts']
        first=watch('ready')
        assert first['started']==first['refused']==0
        # Less free memory than even a single 2048 MiB worker. All limits below
        # apply only to this test group. No CPU or GPU stress allocation.
        set_limit((memory('current') + 1200*MIB + 4095)&~4095)
        limited=watch('limited')
        assert 550*MIB<limited['headroom']<2048*MIB
        assert limited['hard']-limited['current']>=8192*MIB
        code,reply=structured('denied')
        assert code==503 and reply['error']['code']=='constraint_resource_exhausted', (code,reply.get('error'))
        row=watch('denied')
        assert row['started']==row['active']==0 and row['refused']==1
        code,reply=embed('weights')
        result['weights']=code
        retry=time.monotonic()+5.2
        state=health('limited')
        assert code==503 and reply['error']['code']=='embedding_resource_exhausted',(code,reply.get('error'))
        assert state['state']=='degraded' and not state['device_bytes'] and not state['load_attempts']
        chat('plain')
        assert watch('survived')['started']==0
        set_limit(initial)
        watch('restored')
        code,reply=structured('retry')
        assert code==200,(code,reply.get('error'))
        choice=reply['choices'][0]
        assert choice['finish_reason']=='stop' and json.loads(choice['message']['content'])=={'answer':42}
        # The final HTTP byte can be read before the worker destructor returns.
        end=time.monotonic()+3
        row=watch('structured')
        while (row['active'] or row['started']!=row['reaped']) and time.monotonic()<end:
            time.sleep(.025)
            row=watch('reap')
        assert row['started']==row['reaped']==row['refused']==1 and not row['active']
        assert row['optional']==first['optional']
        time.sleep(max(0,retry-time.monotonic()))
        code,reply=embed('recovered')
        result['recovered']=code
        assert code==200,(code,reply.get('error'))
        quality(reply)
        assert health('final')['state']=='ready'
        row=watch('complete')
        assert not row['active'] and row['started']==row['reaped']==1
        assert row['optional']==first['optional']
        assert counters()==events
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
