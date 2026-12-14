"""Two TLS clients, one managed backend, and a temporary private memory.max."""
import base64, hashlib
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
    def health(label=None):
        status,raw=get('/v1/config')
        assert status==200
        state=json.loads(raw)['native_asr_health']
        if label:
            result.setdefault('asr',{})[label]=state
            record()
        return state
    fixture=Path('tests/fixtures/asr/asr_zh.wav').read_bytes()
    boundary='q4t-staging-7bf30e5f29654b09'
    assert boundary.encode() not in fixture
    parts=[]
    for key,value in [('model','qwen3-asr-0.6b'),('language','zh'),('response_format','json')]:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="asr_zh.wav"\r\n'
                  'Content-Type: audio/wav\r\n\r\n').encode())
    wire=b''.join(parts)+fixture+f'\r\n--{boundary}--\r\n'.encode()
    result['fixture_sha256']=hashlib.sha256(fixture).hexdigest()
    result['request_sha256']=hashlib.sha256(wire).hexdigest()
    def transcribe(label):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=105,context=context)) as conn:
            conn.request('POST','/v1/audio/transcriptions',wire,
                         {'Authorization':'Bearer '+keys['beta'],'Content-Type':'multipart/form-data; boundary='+boundary})
            response=conn.getresponse()
            reply=response.read(1<<20)
            (out/(label+'.wire')).write_bytes(reply)
            return response.status,json.loads(reply)
    start=memory('max')
    events=counters()
    try:
        observe('ready',0)
        assert health('initial')['state']=='configured'
        with connect('first','alpha',101) as a:
            charge=metric()
            assert charge==225*MIB
            result['charge']=charge
            observe('held',charge)
            baseline=memory('current')
            with ThreadPoolExecutor(max_workers=1) as pool:
                active=pool.submit(transcribe,'refused')
                deadline=time.monotonic()+28
                while not active.done() and time.monotonic()<deadline:
                    growth=memory('current')-baseline
                    if growth>220*MIB:
                        state=health()
                        if state['load_attempts']==2 and state['state']=='loading':
                            result['asr']['inflight']=state
                            result['growth_before_limit']=growth
                            set_limit(memory('current')+1400*MIB)
                            record()
                            break
                    time.sleep(.008)
                else:raise RuntimeError('missed the active ASR file transfer')
                status,reply=active.result()
            result['refusal']=dict(status=status,error=reply.get('error',{}).get('code'))
            record()
            assert status==503 and reply['error']['code']=='asr_resource_exhausted'
            assert reply['error']['message']=='ASR asset resources unavailable'
            first=health('isolated')
            assert first['device_bytes']==0 and first['load_failures']==1 and first['state']=='degraded'
            retry=time.monotonic()+first['retry_delay_ms']/1000+.25
            observe('isolated',charge)
            ping(a,'after-refusal')
            chat('chat')
            ping(a,'after-chat')
            observe('chat_isolated',charge)
            set_limit(start)
            time.sleep(max(0,retry-time.monotonic()))
            observe('restored',charge)
            status,reply=transcribe('answer')
            result['recovery']=dict(status=status,text=reply.get('text'))
            record()
            assert status==200 and reply['text']=='甚至出现交易几乎停滞的情况。'
            last=health('recovered')
            assert last['state']=='ready' and last['reason']=='none'
            assert last['load_attempts']==3 and last['load_failures']==1 and last['compute_failures']==0
            assert last['device_bytes']>0 and not last['asset_cleanup_pending']
            ping(a,'after-retry')
            observe('finished',charge)
        observe('drained',0)
        assert events==counters()
        result['status']='PASS'
    finally:
        set_limit(start)
        result['restored']=memory('max')==start
        result['events']=counters()
        record()
    return result
