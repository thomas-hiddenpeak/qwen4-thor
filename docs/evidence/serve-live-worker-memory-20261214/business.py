"""Two TLS clients, one managed backend, and a temporary private memory.max."""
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

import trunk,rtc

def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd,old,trunk_port):
    result=dict(old=old,model_pid=proc.pid,ingress_pid=ingress.pid,observations=[],calls=[])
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
        assert os.write(limitfd,raw)==len(raw) and memory('max')==value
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
    margin=512*MIB
    workers=1280*MIB
    media=512*MIB
    estimate=2*1191586416
    def limit(spare):
        value=(memory('current')+spare+4095)&~4095
        assert value<=start
        set_limit(value)
    def metrics():
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            match=re.search(rb'^q4t_'+key+rb'_reserved_bytes ([0-9.eE+-]+)$',buf,re.M)
            return int(float(match[1])) if match else None
        return metric(b'realtime_host'),metric(b'optional_memory')
    def sip():
        status,raw=get('/v1/config')
        assert status==200
        return json.loads(raw)['sip']
    def observe(label,active):
        stop=time.monotonic()+6
        while True:
            session,total=metrics()
            state=sip()
            pids=rtc.children(proc.pid)
            sign=trunk.listeners(proc.pid,[trunk_port])
            if (state['ready']==1 and len(sign)==1 and len(pids)==int(active)
                and session is not None and (session>0 if active else session==0)
                and total==(None if old else session+workers+media*int(active))):break
            if time.monotonic()>=stop:raise AssertionError((label,state,session,total,pids,sign))
            time.sleep(.05)
        check()
        assert ingress.poll() is None
        headroom=memory('max')-memory('current')
        listener=sign[trunk_port]
        obs=dict(label=label,ready=200,limit=memory('max'),headroom=headroom,events=counters(),
                 realtime=session,optional=total,media=pids,sip=state,listener=listener)
        result['observations'].append(obs)
        record()
        assert listener==result['observations'][0]['listener'] and state['worker_losses']==0
        return obs
    def post(path,body,kind):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            conn.request('POST',path,body,{'Authorization':'Bearer '+keys['alpha'],'Content-Type':kind})
            resp=conn.getresponse()
            return resp,resp.read(1<<20)
    @contextmanager
    def call(label,expect):
        with rtc.rtc.peer_offer('OPUS') as (peer,_,_,channel,_,offer,_):
            reply,sdp=post('/v1/realtime/calls',offer.encode(),'application/sdp')
            row=dict(label=label,create=reply.status)
            result['calls'].append(row)
            if reply.status!=201:(out/(label+'.wire')).write_bytes(sdp)
            record()
            assert reply.status==expect,row
            if expect==503:
                assert not reply.getheader('Location') and json.loads(sdp)['error']['code']=='memory_pressure'
                assert not rtc.children(proc.pid)
                row.update(error='memory_pressure',no_worker=True)
                record()
                yield
                return
            assert reply.getheader('Content-Type').startswith('application/sdp')
            assert sdp.startswith(b'v=0') and b'a=fingerprint:' in sdp
            location=reply.getheader('Location')
            assert re.fullmatch(r'/v1/realtime/calls/rtc_[A-Za-z0-9_-]+',location)
            active=rtc.children(proc.pid)
            assert len(active)==1,active
            pid,tick=next(iter(active.items()))
            row.update(pid=pid,start=tick,sdp_sha256=hashlib.sha256(sdp).hexdigest())
            try:
                rtc.rtc.accept_answer(peer,sdp.decode())
                rtc.rtc.wait_for(lambda: channel.get_property('ready-state') ==
                    rtc.rtc.GstWebRTC.WebRTCDataChannelState.OPEN,'peer open')
                row.update(dtls_channel_open=True)
                record()
                yield
                assert rtc.children(proc.pid)==active
                assert channel.get_property('ready-state')==rtc.rtc.GstWebRTC.WebRTCDataChannelState.OPEN
            finally:
                hang,wire=post(location+'/hangup',b'{}','application/json')
                assert hang.status==200 and not wire,(hang.status,len(wire))
                end=time.monotonic()+3
                while rtc.children(proc.pid) and time.monotonic()<end:time.sleep(.02)
                assert not rtc.children(proc.pid)
                row.update(hangup=200,released=True)
                record()
    try:
        observe('idle',False)
        first=health('initial')
        assert first['state']=='configured' and not first['load_attempts']
        with call('first',201):
            session=observe('connected',True)['realtime']
            bound=session+margin+estimate
            limit(bound+960*MIB)
            assert bound<observe('weights-limit',True)['headroom']<bound+workers+media
            status,reply=embed('pressure')
            retry=time.monotonic()+5.2
            result['pressure']=status
            state=health('pressure')
            if old:
                assert status==200 and state['load_attempts']==2
                quality(reply)
            else:
                assert status==503 and reply['error']['code']=='embedding_resource_exhausted',reply.get('error')
                assert state['load_attempts']==state['load_failures']==1 and not state['device_bytes']
            chat('chat')
            observe('survived',True)
            set_limit(start)
        observe('released',False)
        bound=session+margin+workers
        limit(bound+220*MIB)
        assert bound<observe('media-limit',False)['headroom']<bound+media
        with call('limited',201 if old else 503):
            observe('media-result',old)
        set_limit(start)
        observe('restored',False)
        if not old:
            time.sleep(max(0,retry-time.monotonic()))
            status,reply=embed('retry')
            result['retry']=status
            assert status==200
            quality(reply)
            with call('recovered',201):
                observe('readmitted',True)
        final=health('final')
        assert final['state']=='ready' and final['load_attempts']==2 and final['load_failures']==int(not old)
        observe('complete',False)
        assert counters()==events,(counters(),events)
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        if memory('max')!=start:set_limit(start)
        record()
    return result
