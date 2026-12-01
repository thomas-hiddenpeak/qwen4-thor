"""Six installed SDKs place and control independent real calls to a loopback-only TLS carrier."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import parse_http_list, parse_keqv_list

here=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('carrier_business',here/'early-http-carrier.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
IP=core.IP
modes={'python-2.8.1':'generic','python-2.33.0':'generic','python-3.42.1':'resource',
       'python-3.55.1':'resource','node-6.34.0':'generic','node-7.47.0':'resource'}
load,save,require=core.read,core.save,core.require
out=core.out
limits=dict(starts=1,ingress_starts=1,calls=6,sdk_requests=24,attachments=6,controls=180,chats=1,seconds=300)

def prepare():
    core.limits=limits
    core.prepare()
    plan=load(out/'plan.json')
    sdks=load(core.w/'agent-history-sdk-src/build/video-character-sdk/device-plan.json')['sdks']
    selected=os.environ.get('Q4T_DIAL_SDK_CLIENTS',','.join(sdks)).split(',')
    assert set(sdks)==set(modes) and 1<=len(selected)==len(set(selected))<=6 and set(selected)<=set(sdks)
    for n in ('dial-sdk-reader.py','dial-sdk-reader.mjs','dial-sdk-carrier.py','early-http-carrier.py'):
        plan['sources'][str((here/n).relative_to(core.p))]=core.sha(here/n)
    node=Path(shutil.which('node')).resolve(strict=True)
    assert node.is_absolute()
    plan['sdk_files'][str(node)]=core.sha(node)
    plan.update(schema='q4t-outbound-sip-sdk-carrier-v1',sdks={k:sdks[k] for k in selected},node=str(node))
    save(out/'plan.json',plan)

def check_digest(request, name, nonce, password, algorithm, qop):
    header=request[1][name]; assert header.startswith('Digest ')
    fields=parse_keqv_list(parse_http_list(header[7:]))
    method,uri,_=request[0].split()
    assert (fields['realm'],fields['username'],fields['nonce'],fields['uri'],fields['qop'])==('phone','fixture',nonce,uri,qop)
    def h(raw):return hashlib.new(algorithm,raw).hexdigest()
    secret=h(('fixture:phone:'+password).encode())
    entity=':'+h(request[2]) if qop=='auth-int' else ''
    ha2=h((method+':'+uri+entity).encode())
    assert fields['response']==h(':'.join((secret,nonce,fields['nc'],fields['cnonce'],qop,ha2)).encode())

class Stage(core.Stage):
    limits=limits
    def sdk(self, name, op, role, body, sid='', expected=200):
        self.budget('sdk_requests'); runtime=self.plan['sdks'][name]
        program=([runtime,'-I','-B',here/'dial-sdk-reader.py'] if name.startswith('python-') else
                 [self.plan['node'],here/'dial-sdk-reader.mjs',runtime])
        ca=self.plan['tls']['certificate']
        env=dict(os.environ,NODE_EXTRA_CA_CERTS=ca)
        arg=dict(sdk=name,action=op,role=role,id=sid,body=body,base=f'https://127.0.0.1:{self.plan["public_port"]}/v1',
                 ca=ca,key=self.keys[role],expected=expected)
        run=subprocess.run(program,input=json.dumps(arg),text=True,capture_output=True,env=env,cwd=here,timeout=17)
        if run.returncode:
            # SDK errors can contain headers and bodies. Retain only local frame locations.
            where=[re.search(r'dial-sdk-reader\.(?:py|mjs)(?::|", line )([0-9]+)',l) for l in run.stderr.splitlines()]
            raise RuntimeError(f'{name} {op}: SDK failed at lines {[x[1] for x in where if x]}, exit {run.returncode}')
        row=json.loads(run.stdout)
        lang,version=name.split('-',1)
        path='/v1/live/sessions'+('' if op=='create' else '/'+sid+'/'+op)
        assert (row['sdk'],row['mode'],row['method'],row['path'],row['query'],row['role'],row['action'],
                row['lang'],row['version'],row['status'])==(name,modes[name],'POST',path,'',role,op,
                          'python' if lang=='python' else 'js',version,expected)
        assert re.fullmatch(r'req-[0-9a-f]{32}',row['trace']) and not any(r['trace']==row['trace'] for r in self.rows)
        if expected==201:
            data=row['reply'];assert set(data)=={'session','transport'} and set(data['session'])=={'id'}
            assert data['transport']=={'type':'sip'} and re.fullmatch(r'live_[a-f0-9]{32}',data['session']['id'])
        elif expected==200:
            assert row['bytes']==0 and 'reply' not in row and row['reply_sha256']==hashlib.sha256(b'').hexdigest()
        else:assert row['reply']['error']['code'] and expected==404
        self.rows.append(row)
        save(out/'sdk-wire.json',self.rows)
        return row
    def call(self, name, server):
        self.budget('calls')
        password=secrets.token_hex(24)
        trunk=dict(provider_url=f'sips:{IP}:{server.getsockname()[1]}',caller_number='+12025550144',
                   auth=dict(type='digest',username='fixture',password=password))
        request=dict(session=dict(model='qwen3.8-flash-next'),transport=dict(type='sip',destination='+12025550143',trunk=trunk))
        sid=self.sdk(name,'create','alpha',request,expected=201)['reply']['session']['id']
        with ExitStack() as stack:
            peer=self.carrier(stack,server);invite=peer.read()
            assert invite[0].startswith('INVITE sips:+12025550143@') and invite[1]['content-type']=='application/sdp'
            assert b'RTP/SAVP 111 0 8' in invite[2] and b'inline:' in invite[2]
            live=self.attach(stack,sid)
            peer.response(invite,'180 Ringing');self.event(live,sid,'transport.ringing')
            udp=[stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM)) for _ in range(2)]
            for u in udp:u.bind((IP,0))
            audio=(f'v=0\r\no=- 1 1 IN IP4 {IP}\r\ns=carrier\r\nc=IN IP4 {IP}\r\nt=0 0\r\n'
                   f'm=audio {udp[0].getsockname()[1]} RTP/SAVP 0\r\na=rtpmap:0 PCMU/8000\r\n'
                   f'a=rtcp:{udp[1].getsockname()[1]} IN IP4 {IP}\r\na=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:'
                   +base64.b64encode(secrets.token_bytes(30)).decode()+'\r\n').encode()
            contact=f'sips:phone@{IP}:{server.getsockname()[1]}'
            peer.response(invite,'200 OK',extra={'Contact':'<'+contact+'>','Content-Type':'application/sdp'},body=audio)
            ack=peer.read();assert ack[0].startswith('ACK '+contact) and ack[2]==b''
            self.event(live,sid,'transport.answered')
            refer_body={'target_uri':'tel:+12025550145'}
            self.sdk(name,'refer','beta',refer_body,sid,404)
            with ThreadPoolExecutor(max_workers=1) as thread:
                referred=thread.submit(self.sdk,name,'refer','alpha',refer_body,sid)
                refer=peer.read();assert refer[0].startswith('REFER ') and refer[1]['refer-to']=='<tel:+12025550145>'
                peer.response(refer,'407 Proxy Authentication Required',extra={'Proxy-Authenticate':
                    'Digest realm="phone", nonce="transfer", algorithm=SHA-256, qop="auth"'})
                retried=peer.read()
                assert retried[0]==refer[0] and retried[1]['via']!=refer[1]['via'] and retried[1]['refer-to']==refer[1]['refer-to']
                assert int(retried[1]['cseq'].split()[0])==int(refer[1]['cseq'].split()[0])+1
                check_digest(retried,'proxy-authorization','transfer',password,'sha256','auth')
                peer.response(retried,'202 Accepted')
                peer.send('NOTIFY '+invite[1]['contact'].strip('<>')+' SIP/2.0',
                          {'Via':f'SIP/2.0/TLS {IP}:5061;branch=z9hG4bKsdk','To':ack[1]['from'],'From':ack[1]['to'],
                           'Call-ID':ack[1]['call-id'],'CSeq':'9 NOTIFY','Event':'refer;id='+retried[1]['cseq'].split()[0],
                           'Subscription-State':'terminated;reason=noresource','Content-Type':'message/sipfrag'},b'SIP/2.0 200 OK\r\n')
                assert peer.read()[0].startswith('SIP/2.0 200') and referred.result(12)['status']==200
                finished=thread.submit(self.sdk,name,'hangup','alpha',{},sid)
                bye=peer.read();assert bye[0].startswith('BYE ')
                peer.response(bye,'401 Unauthorized',extra={'WWW-Authenticate':
                    'Digest realm="phone", nonce="end", algorithm=SHA-512-256, qop="auth-int"'})
                repeat=peer.read();assert repeat[0]==bye[0] and repeat[1]['via']!=bye[1]['via']
                assert int(repeat[1]['cseq'].split()[0])==int(bye[1]['cseq'].split()[0])+1
                check_digest(repeat,'authorization','end',password,'sha512_256','auth-int')
                peer.response(repeat,'200 OK')
                assert finished.result(12)['status']==200
        return dict(sdk=name,id=sid,created_before_carrier_reply=True,refer_challenge=407,refer_final=202,
                    notify=200,bye_challenge=401,bye_final=200,cross_scope=404)
    def business(self):
        self.rows=[]; self.events=[]; completed=[]
        self.snapshot('before')
        with socket.socket() as server:
            server.settimeout(9);server.bind((IP,0));server.listen(3)
            for name in self.plan['sdks']:
                completed.append(self.call(name,server));save(out/'carrier-receipts.json',completed)
        self.same_model();self.core('chat-after-sdk-dial');self.snapshot('final-drained')
        assert len(self.rows)==4*len(completed) and len({x['id'] for x in completed})==len(completed)
        save(out/'business.json',dict(status='PASS',calls=completed,rows=self.rows,events=self.events,core='42'))
if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare()
    else:
        core.Stage=Stage
        core.run()
