"""Five sequential native TLS WebRTC allocations with real loopback SDP."""
import hashlib, json, os, re, ssl, time
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path
from tools.serve_live import webrtc_media_acceptance as rtc
from tools.serve_live.webrtc_fixture_plugins import software_plugins
from tools.serve_recovery.outer_tree import direct_candidate

def configure(out, host):
    nice=host/'.q4t-work/serve-live-20261123/webrtc-media/deps/root/usr/lib/aarch64-linux-gnu/gstreamer-1.0'
    software_plugins(out/'audio-plugins',os.environ,retained=nice,codecs=('OPUS',))
    os.environ.update(GST_REGISTRY_1_0=str(out/'gst.bin'), GST_REGISTRY_UPDATE='yes')
    rtc.Gst.init(None)

def children(owner):
    result={}
    for child in Path('/proc').glob('[0-9]*'):
        try:
            raw=(child/'stat').read_bytes()
            start=direct_candidate(raw,owner)
            if start is None:continue
            cmd=(child/'cmdline').read_bytes().split(b'\0')
            if cmd[0]!=b'q4t-live-webrtc':continue
            result[int(child.name)]=start
        except (FileNotFoundError,ProcessLookupError):
            pass
    return result

def run(port,ca,keys,model,out,get,proc,ingress):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,calls=[])
    ctx=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def request(path,body,kind):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=ctx)) as conn:
            conn.request('POST',path,body,{'Authorization':'Bearer '+keys['alpha'],'Content-Type':kind})
            resp=conn.getresponse()
            data=resp.read(1<<20)
            if resp.status not in (200,201):
                (out/'error.wire').write_bytes(data)
                raise ValueError((path,resp.status))
            return resp,data
    def healthy():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0]==200
    healthy()
    assert not children(proc.pid)
    for i in range(5):
        with rtc.peer_offer('OPUS') as (_,_,_,_,_,offer,_):
            reply,sdp=request('/v1/realtime/calls',offer.encode(),'application/sdp')
            assert reply.status==201 and reply.getheader('Content-Type').startswith('application/sdp')
            assert sdp.startswith(b'v=0') and b'a=fingerprint:' in sdp
            location=reply.getheader('Location')
            assert re.fullmatch(r'/v1/realtime/calls/rtc_[A-Za-z0-9_-]+',location)
            active=children(proc.pid)
            assert len(active)==1,active
            pid,start=next(iter(active.items()))
            assert all(r['pid']!=pid or r['start']!=start for r in result['calls'])
            hang,wire=request(location+'/hangup',b'{}','application/json')
            assert hang.status==200 and not wire,(hang.status,len(wire))
            state=Path('/proc')/str(pid)/'stat'
            def released():
                try: return direct_candidate(state.read_bytes(),proc.pid)!=start
                except (FileNotFoundError,ProcessLookupError):return True
            end=time.monotonic()+3
            while not released() and time.monotonic()<end:time.sleep(.02)
            assert released() and not children(proc.pid)
            healthy()
            result['calls'].append(dict(pid=pid,start=start,create=201,hangup=200,released=True,
                sdp_sha256=hashlib.sha256(sdp).hexdigest(),http_ready=200))
            record()
    body=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
              temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    (out/'chat.json').write_text(json.dumps(body))
    reply,wire=request('/v1/chat/completions',json.dumps(body).encode(),'application/json')
    (out/'chat.wire').write_bytes(wire)
    answer=json.loads(wire)['choices'][0]
    assert reply.status==200 and answer['message']['content'].strip()=='42' and answer['finish_reason']=='stop'
    result['chat']=dict(status=200,answer='42')
    healthy()
    record()
    return result
