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
        assert b'Shared reservations for large application bodies' in buf
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),body=metric('request_body_bytes'),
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
    def ask(name,tenant,wire,expected,chunked=False):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            payload=[wire[i:i+3199] for i in range(0,len(wire),3199)] if chunked else wire
            conn.request('POST','/v1/chat/completions',payload,
                         {'Authorization':'Bearer '+keys[tenant],'Content-Type':'application/json'},encode_chunked=chunked)
            response=conn.getresponse()
            raw=response.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result[name]=dict(status=response.status,tenant=tenant,bytes=len(wire),chunked=chunked)
            record()
            assert response.status==expected,(name,response.status,raw[:160])
            response=json.loads(raw)
            if expected==503:
                err=response['error']
                assert err['code']=='body_capacity_exhausted' and err['param']=='body',err
            else:
                reply=response['choices'][0]
                assert reply['message']['content'].strip()=='42' and reply['finish_reason']=='stop'
    def released(label):
        until=time.monotonic()+3
        row=watch(label)
        while (row['body'] or row['optional']!=first['optional']) and time.monotonic()<until:
            time.sleep(.04)
            row=watch(label+'-waiting')
        assert not row['body'] and row['optional']==first['optional']
    body=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
              temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    raw=json.dumps(body).encode()
    (out/'prompt.json').write_bytes(raw)
    small=raw.ljust(65536)
    bulk=raw.ljust(2*MIB+1)
    assert json.loads(bulk)==json.loads(small)==body
    try:
        first=watch('ready')
        assert first['body']==0 and first['optional']>=2048*MIB
        def held(label,amount,shared):
            until=time.monotonic()+5
            while True:
                row=watch(label)
                if row['body']==amount:
                    assert row['optional']==first['optional']+shared
                    return
                assert time.monotonic()<until,(amount,row)
                time.sleep(.06)
        # A real TLS client reaches the 33rd coalesced 64 KiB block. Require
        # the engine to cover the live allocation, not just 33 decoded blocks.
        target=2*MIB+65536
        prefix=raw.ljust(target+1)
        with closing(HTTPSConnection('127.0.0.1',port,timeout=12,context=context)) as client:
            client.request('POST','/v1/chat/completions',headers={
                'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json',
                'Transfer-Encoding':'chunked'})
            def chunk(data):
                client.send(b'%x\\r\\n'%len(data)+data+b'\\r\\n')
            chunk(prefix)
            held('chunk-hold',target,4*MIB)
            set_limit((memory('current')+1200*MIB+4095)&~4095)
            low=watch('limited')
            assert 550*MIB<low['headroom']<2048*MIB and low['hard']-low['current']>=8192*MIB
            # The 65th block needs a new 8 MiB buffer. Do not send the
            # terminator. The refusal must interrupt an unfinished upload.
            chunk(b' '*(2*MIB))
            response=client.getresponse()
            wire=response.read(1<<20)
            (out/'denied.wire').write_bytes(wire)
            result['denied']=dict(status=response.status,tenant='alpha',bytes=len(prefix)+2*MIB,
                                  chunked=True,terminated=False)
            record()
            assert response.status==503,(response.status,wire[:130])
            err=json.loads(wire)['error']
            assert err['code']=='body_capacity_exhausted' and err['param']=='body',err
        released('rejected')
        ask('small','beta',small,200)
        released('survived')
        set_limit(initial)
        watch('restored')
        declared=len(bulk)
        sent=196608
        with closing(HTTPSConnection('127.0.0.1',port,timeout=7,context=context)) as client:
            client.request('POST','/v1/chat/completions',raw.ljust(sent),
                           {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json',
                            'Content-Length':str(declared)})
            result['partial']=dict(declared=declared,sent=sent)
            held('fixed-hold',declared,3*MIB)
        released('aborted')
        ask('retry','alpha',bulk,200)
        released('fixed')
        ask('segmented','beta',prefix,200,True)
        released('complete')
        assert counters()==events
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
