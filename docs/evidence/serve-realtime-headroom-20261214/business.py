"""Two TLS clients, one managed backend, and a temporary private memory.max."""
import base64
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
    def chat():
        body=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                  temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
        (out/'chat.json').write_text(json.dumps(body))
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            conn.request('POST','/v1/chat/completions',json.dumps(body),
                         {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
            answer=conn.getresponse()
            wire=answer.read(1<<20)
            (out/'chat.wire').write_bytes(wire)
            assert answer.status==200
            reply=json.loads(wire)['choices'][0]
            assert reply['message']['content'].strip()=='42' and reply['finish_reason']=='stop'
            result['chat']=dict(status=200,answer='42',tenant='alpha')
            record()
    start=memory('max')
    events=counters()
    try:
        observe('ready',0)
        set_limit(memory('current')+620*MIB)
        assert 512*MIB<observe('below_one',0)<736*MIB
        with connect('initial_refusal','alpha',503):pass
        assert observe('initial_uncharged',0)<736*MIB
        set_limit(memory('current')+850*MIB)
        assert 752*MIB<observe('one_only',0)<960*MIB
        with connect('first','alpha',101) as a:
            charge=metric()
            assert 224*MIB<=charge<=240*MIB
            result['charge']=charge
            enough=charge+512*MIB
            both=2*charge+512*MIB
            assert enough<observe('held',charge)<both
            with connect('second_refusal','beta',503):pass
            assert enough<observe('retained',charge)<both
            ping(a,'retained')
        assert enough<observe('first_released',0)<both
        with connect('reassigned','beta',101) as b:
            observe('second_held',charge)
            ping(b,'reassigned')
            # Do not mix first-generation memory growth with the test of
            # immediate re-admission under exactly the previous kernel limit.
            with connect('reassigned_refusal','alpha',503):pass
            assert enough<observe('held_after_reassign',charge)<both
            chat()
            ping(b,'after-chat')
            observe('after_chat',charge)
            set_limit(start)
            assert observe('restored',charge)>both
            with connect('second_after_restore','alpha',101) as a:
                observe('both',charge*2)
                ping(a,'both-alpha')
                ping(b,'both-beta')
        observe('drained',0)
        assert events==counters()
        result['status']='PASS'
    finally:
        set_limit(start)
        result['restored']=memory('max')==start
        result['events']=counters()
        record()
    return result
