"""Two TLS clients, one managed backend, and a temporary private memory.max."""
import base64, hashlib, math, struct
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from hashlib import sha1
from http.client import HTTPSConnection, HTTPResponse
import json
import os
from pathlib import Path
import re
import socket
import ssl
import time

MIB=1024**2

def run(port,ca,keys,model,out,get,proc,leaf,limitfd):
    result=dict(observations=[],upgrades=[],pongs=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def memory(key):return int((leaf/('memory.'+key)).read_text())
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    def check():
        assert proc.poll() is None and get('/readyz')[0]==200
        assert Path('/proc',str(proc.pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def metric():
        status,buf=get('/metrics')
        assert status==200
        value=re.search(rb'^q4t_realtime_host_reserved_bytes ([0-9.e+]+)$',buf,re.M)
        assert value
        return int(float(value[1]))
    def observe(label,total=None):
        check()
        stop=time.monotonic()+7
        value=metric()
        while total is not None and value!=total and time.monotonic()<stop:
            time.sleep(.1)
            value=metric()
        free=memory('max')-memory('current')
        result['observations'].append(dict(label=label,pid=proc.pid,ready=200,
            limit=memory('max'),headroom=free,reserved=value,events=counters()))
        record()
        assert total is None or value==total,(label,value,total)
        return free
    def set_limit(value):
        assert value>=memory('current')+550*MIB
        raw=(str(value)+'\n').encode()
        os.lseek(limitfd,0,0)
        assert os.write(limitfd,raw)==len(raw) and memory('max')==value
    @contextmanager
    def connect(label,tenant,expected):
        with socket.create_connection(('127.0.0.1',port),timeout=10) as raw, \
             context.wrap_socket(raw,server_hostname='127.0.0.1') as client:
            nonce=base64.b64encode(os.urandom(16)).decode()
            client.sendall(('GET /v1/responses HTTP/1.1\r\nHost: 127.0.0.1:'+str(port)+
                '\r\nAuthorization: Bearer '+keys[tenant]+'\r\nUpgrade: websocket\r\nConnection: Upgrade'
                '\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: '+nonce+'\r\n\r\n').encode())
            with HTTPResponse(client) as reply:
                reply.begin()
                row=dict(label=label,tenant=tenant,status=reply.status)
                result['upgrades'].append(row)
                if reply.status==101:
                    accept=base64.b64encode(sha1((nonce+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()).decode()
                    assert reply.getheader('Sec-WebSocket-Accept')==accept
                    row['upgrade_verified']=True
                else:
                    wire=reply.read(65536)
                    (out/(label+'.wire')).write_bytes(wire)
                    row['error']=json.loads(wire)['error']['code']
                record()
                assert reply.status==expected,row
                if expected==503:
                    assert row['error']=='memory_pressure'
                    yield None
                else:
                    yield client
                    frame(client,8,b'\x03\xe8')
    def frame(client,opcode,payload):
        mask=os.urandom(4)
        client.sendall(bytes([0x80|opcode,0x80|len(payload)])+mask+
                       bytes(b^mask[i%4] for i,b in enumerate(payload)))
    def ping(client,label):
        payload=label.encode()
        frame(client,9,payload)
        expected=bytes([0x8a,len(payload)])+payload
        value=b''
        while len(value)<len(expected):
            chunk=client.recv(len(expected)-len(value))
            assert chunk
            value+=chunk
        assert value==expected
        result['pongs'].append(label)
        record()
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
    start=memory('max')
    events=counters()
    try:
        observe('ready',0)
        first=health('initial')
        assert first['state']=='configured' and not first['load_attempts']
        chat('warmup')
        observe('warm',0)
        needed=2*1191586416+512*MIB
        result['load_required']=needed
        with connect('first','alpha',101) as a:
            charge=metric()
            assert charge==225*MIB
            result['charge']=charge
            limit=(memory('current')+needed+162*MIB)//4096*4096
            set_limit(limit)
            assert needed<observe('held',charge)<needed+charge
            status,reply=embed('refused')
            result['blocked_embedding']=dict(status=status,error=reply.get('error',{}).get('code'))
            record()
            assert status==503 and reply['error']['code']=='embedding_resource_exhausted'
            degraded=health('isolated')
            assert degraded['state']=='degraded' and degraded['load_attempts']==1 and degraded['device_bytes']==0
            assert degraded['reason']==reply['error']['code'] and degraded['load_failures']==1
            retry=time.monotonic()+degraded['retry_delay_ms']/1000+.25
            assert needed<observe('retained',charge)<needed+charge
            ping(a,'after-refusal')
            chat('chat')
            ping(a,'after-chat')
            observe('chat_isolated',charge)
        observe('released',0)
        time.sleep(max(0,retry-time.monotonic()))
        assert needed<observe('retry',0)<needed+charge
        with ThreadPoolExecutor(max_workers=1) as pool:
            active=pool.submit(embed,'answer')
            end=time.monotonic()+12
            while time.monotonic()<end and not active.done():
                state=health(None)
                if state['load_attempts']==2 and state['state']=='loading':break
                time.sleep(.025)
            else:raise RuntimeError('Did not observe a weight load')
            result['embedding_health']['inflight']=state
            assert charge+512*MIB<observe('uploading',0)<needed+charge
            with connect('during_load','alpha',503):pass
            assert charge+512*MIB<observe('refusal_uncharged',0)<needed+charge
            assert health('still_loading')['state']=='loading'
            status,reply=active.result()
            result['recovered_embedding']=status
            record()
            assert status==200,reply.get('error')
            quality(reply)
        ready=health('recovered')
        assert ready['state']=='ready' and ready['reason']=='none'
        assert ready['device_bytes']>0 and ready['load_attempts']==2 and ready['load_failures']==1
        assert observe('finished',0)>charge+512*MIB
        with connect('after_load','alpha',101) as a:
            observe('readmitted',charge)
            ping(a,'after-load')
        observe('drained',0)
        assert memory('max')==limit
        assert events==counters()
        result['status']='PASS'
    finally:
        set_limit(start)
        result['restored']=memory('max')==start
        result['events']=counters()
        record()
    return result
