"""Two local SIP listeners, independent mTLS carrier, SDK and native TLS."""
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
import base64
import hashlib
import json
import os
import secrets
import select
import signal
import socket
import ssl
import subprocess
import time

from tools.serve_gateway import tls_fixture
from tools.serve_live.test_sip_trunk import PEER, Peer
from tools.serve_recovery.outer_tree import direct_candidate
from tools.serve_service.package import save, sha

def receive(sub):
    assert select.select([sub.stdout], [], [], 10)[0], 'subscriber timeout'
    value = json.loads(sub.stdout.readline())
    assert 'error' not in value, value
    return value

@contextmanager
def scenario(root, sdk, out, front, tls, keys, ports):
    with TemporaryDirectory(dir=out) as directory:
        pki = Path(directory)
        ca = tls_fixture.ca(pki/'ca')
        now = int(time.time())
        def issue(name, purpose, subject):
            return tls_fixture.issue(pki/name, name, ca, now-120, now+3600,
                                     purpose=purpose, host=subject)
        cert, key = issue('listener', 'serverAuth', 'server.test')
        carrier = issue('carrier', 'clientAuth', PEER)
        hook_cert, hook_key = issue('subscriber', 'serverAuth', 'localhost')
        listener = pki/'listener'
        (listener/'agent.pem').write_bytes(cert.read_bytes()+key.read_bytes())
        (listener/'agent.pem').chmod(0o600)
        (listener/'cafile.pem').write_bytes(ca[0].read_bytes())
        secret = 'whsec_' + base64.b64encode(secrets.token_bytes(32)).decode()
        api = dict(baseURL=f'https://127.0.0.1:{front}/v1',
                   ownerKey=keys['alpha'], otherKey=keys['beta'])
        assert json.loads((sdk/'package.json').read_text())['version']=='7.47.0'
        with (out/'subscriber.log').open('xb') as log:
            sub = subprocess.Popen(['node', str(root/'tools/serve_live/sip_webhook_peer.mjs'), str(sdk)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, bufsize=0,
                env=dict(os.environ, NODE_EXTRA_CA_CERTS=tls['certificate'], CUDA_VISIBLE_DEVICES=''))
        try:
            config = dict(cert=str(hook_cert), key=str(hook_key),secret=secret,
                          api=api, responses=[204,204])
            sub.stdin.write((json.dumps(config)+'\n').encode())
            port = receive(sub)['port']
            network = dict(allow_http=False, public_networks=False, allowed_hosts=['localhost'],
                           allowed_networks=['127.0.0.1/32','::1/128'], ports=[port],
                           timeout_ms=10000, max_redirects=0, ca_file=str(ca[0]))
            entries = [dict(client_id='alpha', listen_ip='127.0.0.1', port=p,
                            certificate_dir=str(listener), peer_subject=PEER,
                            webhook=dict(url=f'https://localhost:{port}/calls', secret=secret,
                                         network=network)) for p in ports]
            path=pki/'trunks.json'
            save(path, dict(trunks=entries))
            ctx=ssl.create_default_context(cafile=ca[0])
            ctx.load_cert_chain(*carrier)
            yield path, sub, ctx
        finally:
            if sub.poll() is None:
                sub.terminate()
                try: sub.wait(3)
                except subprocess.TimeoutExpired:
                    sub.kill()
                    sub.wait(3)
            sub.stdin.close()
            sub.stdout.close()

def call(port, sub, ctx):
    token = secrets.token_hex(8)
    with ExitStack() as stack:
        raw = stack.enter_context(socket.create_connection(('127.0.0.1',port), timeout=10))
        sock = stack.enter_context(ctx.wrap_socket(raw, server_hostname='server.test'))
        peer = Peer(sock, f'127.0.0.1:{port}')
        stack.callback(peer.reader.close)
        peer.send('INVITE',token)
        tag = peer.response(180,'INVITE',token)
        notice = receive(sub)
        event=notice['event']
        assert event['type']=='live.transport.incoming' and event['data']['type']=='sip'
        assert event['data']['session_id'].startswith('live_')
        assert any(h['name'].lower()=='call-id' and h['value']==token+'@peer.test'
                   for h in event['data']['sip_headers'])
        if not sock.pending():
            ready,_,_=select.select([sock,sub.stdout],[],[],9)
            if sub.stdout in ready:
                raise AssertionError(receive(sub))
        assert peer.response(486,'INVITE',token)==tag
        assert not select.select([sub.stdout], [], [], .15)[0]
        peer.send('ACK',token,to_tag=tag)
        control=receive(sub)['control']
        assert control==dict(foreign=404,invalid=400,owner=200,empty=True,retired=404),control
        return dict(port=port,event=event['id'],type=event['type'],body_sha256=notice['digest'],
                    verified_call_id=True,disposition=[180,486,'ACK'],control=control)

def listeners(owner, ports):
    result={}
    for child in Path('/proc').glob('[0-9]*'):
        try:
            start = direct_candidate((child/'stat').read_bytes(),owner)
            if start is None: continue
            argv = (child/'cmdline').read_bytes().split(b'\0')
            if argv[0]!=b'q4t-live-sip' or argv[1:3]!=[b'3',b'127.0.0.1']:continue
            port=int(argv[3])
            assert port in ports and port not in result
            result[port]=dict(pid=int(child.name),start=start)
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result

def run(port,ca,keys,model,out,get,proc,ports,sub,ctx,ingress):
    result=dict(steps=[],calls=[],sdk='7.47.0')
    context=ssl.create_default_context(cafile=ca)
    def record():
        save(out/'business.json',result)
    def observe(label, **expected):
        limit=time.monotonic()+6
        while time.monotonic()<limit:
            assert proc.poll() is None and ingress.poll() is None
            assert get('/readyz')[0]==200
            status,raw=get('/v1/config')
            assert status==200
            sip=json.loads(raw)['sip']
            assert sip['activation_failures']==sip['webhook_failures']==0,sip
            if all(sip[k]==v for k,v in expected.items()):
                result['steps'].append(dict(label=label,model_pid=proc.pid,ingress_pid=ingress.pid,
                                             http_ready=200,sip=sip))
                record()
                return
            time.sleep(.025)
        raise AssertionError((label,sip,expected))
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
    observe('initial',configured=2,ready=2,worker_losses=0,recovery_attempts=0)
    original=listeners(proc.pid,ports)
    assert set(original)==set(ports),original
    result['before']=original
    record()
    victim=original[ports[0]]
    fd=os.pidfd_open(victim['pid'])
    try:
        assert proc.poll() is None and listeners(proc.pid,ports)==original
        signal.pidfd_send_signal(fd,signal.SIGKILL)
    finally:
        os.close(fd)
    observe('degraded',ready=1,worker_losses=1,recovery_attempts=0)
    result['calls'].append(call(ports[1],sub,ctx))
    record()
    chat('chat1')
    observe('restored',ready=2,worker_losses=1,recovery_attempts=1,webhooks_delivered=1)
    recovered=listeners(proc.pid,ports)
    assert recovered[ports[1]]==original[ports[1]] and recovered[ports[0]]!=victim
    result['after']=recovered
    result['calls'].append(call(ports[0],sub,ctx))
    assert result['calls'][0]['event']!=result['calls'][1]['event']
    record()
    chat('chat2')
    observe('complete',ready=2,worker_losses=1,recovery_attempts=1,webhooks_delivered=2)
    assert listeners(proc.pid,ports)==recovered
    assert not select.select([sub.stdout],[],[],.2)[0]
    return result
