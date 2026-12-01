"""Two isolated carrier transactions through the candidate's usual TLS HTTP and WSS entry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import base64, hashlib, http.client, json, os, re, secrets, socket, ssl, subprocess, sys, time, uuid
from pathlib import Path
b=Path(__file__).resolve().parent
p=b.parents[1];w=p.parent;root=w.parents[1]
sys.path.insert(0,str(p))
import websocket
from tools.serve_live import responses_acceptance as configured, worker_runtime
from tools.serve_live.test_sip_outbound import Carrier
from tools.serve_recovery import journal
from tools.serve_realtime.ingress_fixture import certificate
from tools.serve_service.package import read,save,sha,require
IP='93.184.216.34'
snapshot=w/'agent-history-sdk-src/build/live-call-sdk/issued-03'
engine=p/'build/engine'
limits=dict(starts=1,ingress_starts=1,calls=2,public_requests=5,attachments=4,controls=120,chats=1,seconds=300)
names=('q4t-live-webrtc','q4t-live-sip','q4t-sip-media')
out=b/sys.argv[2]
assert re.fullmatch(r'http-[0-9]{2}',out.name)
def prepare():
    out.mkdir(mode=0o700)
    require(not subprocess.run(['mountpoint','-q','/etc/ssl/certs/ca-certificates.crt']).returncode==0,
            'prepare outside the carrier namespace')
    plan=read(snapshot/'plan.json')
    policy=read(snapshot/'client-policy.json');policy['gateway_token']=secrets.token_hex(32)
    save(out/'client-policy.json',policy)
    (out/'client-policy.json').chmod(0o600)
    tls=certificate(out/'tls')
    (out/'carrier').mkdir(mode=0o700)
    subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
                    '-nodes','-keyout',out/'carrier/key.pem','-out',out/'carrier/cert.pem',
                    '-subj','/CN=q4t-isolated-carrier','-addext','subjectAltName=IP:'+IP,'-days','1'],
                   check=True,capture_output=True)
    pins={n:sha(engine/n) for n in names}
    for n,h in pins.items():worker_runtime.check(engine/n,h)
    with ExitStack() as stack:
        sockets=[stack.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:sock.bind(('127.0.0.1',0))
        port,ops,public=[sock.getsockname()[1] for sock in sockets]
    sources=[Path(__file__),p/'tools/serve_live/test_sip_outbound.py',
             p/'tools/serve_live/worker_runtime.py',p/'tools/serve_realtime/transcription_acceptance.py',
             p/'tools/serve_live/fixture_acceptance.py',p/'tools/serve_live/responses_acceptance.py']
    plan.update(schema='q4t-native-outbound-sip-initial-sdp-check-v1',limits=limits,output=str(out),port=port,
                operations_port=ops,public_port=public,binary=str(engine/'q4t'),binary_sha256=sha(engine/'q4t'),
                workers=pins,tls=tls,tls_files={tls[n]:sha(Path(tls[n])) for n in ('key','certificate')},
                client_policy_sha256=sha(out/'client-policy.json'),sources={str(n.relative_to(p)):sha(n) for n in sources},
                carrier_ca=sha(out/'carrier/cert.pem'))
    save(out/'plan.json',plan)
class Stage(configured.Stage):
    limits=limits
    def extra_model_args(self):
        pins=','.join(self.plan['workers'][n] for n in names)
        return super().extra_model_args()+['--live-worker-sha256',pins]
    def post(self,path,body,expected):
        conn=http.client.HTTPSConnection('127.0.0.1',self.plan['public_port'],timeout=9,
                 context=ssl.create_default_context(cafile=self.plan['tls']['certificate']))
        try:
            conn.request('POST',path,json.dumps(body),{'Authorization':'Bearer '+self.keys['alpha'],
                                                       'Content-Type':'application/json'})
            response=conn.getresponse();raw=response.read(65537)
            require(len(raw)<=65536,'HTTP response length')
            data=json.loads(raw) if raw else {}
            self.http_rows.append(dict(path=path,status=response.status,trace=response.getheader('x-request-id'),
                                       error=data.get('error',{}).get('code'),param=data.get('error',{}).get('param'),
                                       diagnostic=str(data.get('error',{}).get('message',''))[:170],bytes=len(raw)))
            save(out/'http.json',self.http_rows)
            require(response.status==expected, f'{path} status={response.status}, code={data.get("error",{}).get("code")}')
            return data
        finally:conn.close()
    def create(self,listener):
        self.budget('calls');self.budget('public_requests')
        provider=f'sips:{IP}:{listener.getsockname()[1]}'
        trunk=dict(provider_url=provider,caller_number='+12025550144',
                   auth=dict(type='digest',username='fixture',password=secrets.token_hex(16)))
        result=self.post('/v1/live/sessions',dict(session=dict(model='qwen3.8-flash-next'),
                         transport=dict(type='sip',destination='+12025550143',trunk=trunk)),201)
        require(set(result)=={'session','transport'} and result['transport']=={'type':'sip'}
                and set(result['session'])=={'id'},'create response shape')
        sid=result['session']['id'];require(re.fullmatch(r'live_[a-f0-9]{32}',sid),'session ID')
        return sid
    def attach(self,stack,sid,role='alpha'):
        self.budget('attachments')
        client=websocket.create_connection(f'wss://127.0.0.1:{self.plan["public_port"]}/v1/live/sessions/{sid}/attach?graceful_close=true',
               header=['Authorization: Bearer '+self.keys[role]],timeout=5,suppress_origin=True,
               http_no_proxy=['127.0.0.1'],
               sslopt={'ca_certs':self.plan['tls']['certificate'],'cert_reqs':ssl.CERT_REQUIRED})
        stack.callback(client.close,timeout=1)
        return client
    def event(self,client,sid,kind):
        until=time.monotonic()+6
        for _ in range(35):
            require(time.monotonic()<until,'WSS progress deadline')
            raw=client.recv();require(isinstance(raw,str) and 0<len(raw)<2**18,'WSS event')
            event=json.loads(raw)
            if event['type']!=kind:continue
            require(event.get('session_id')==sid and re.fullmatch(r'event_[a-f0-9]{32}',event.get('event_id','')),
                    'outbound event identity')
            if kind=='transport.failed':
                require(set(event['error'])=={'code','type','message'} and event['error']['type']=='call_error'
                        and event['error']['code']=='sip_busy','carrier failure')
            self.events.append(dict(session=sid,type=kind,event=event['event_id'],error=event.get('error',{}).get('code')))
            save(out/'progress.json',self.events);return event
        raise AssertionError('missing WSS event '+kind)
    def carrier(self,stack,server):
        stream=stack.enter_context(server.accept()[0]);stream.settimeout(6)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(out/'carrier/cert.pem',out/'carrier/key.pem')
        peer=Carrier(stack.enter_context(ctx.wrap_socket(stream,server_side=True)))
        stack.callback(peer.reader.close)
        return peer
    def business(self):
        self.events=[];self.http_rows=[]
        self.snapshot('before')
        with ExitStack() as stack:
            server=stack.enter_context(socket.socket());server.settimeout(6);server.bind((IP,0));server.listen(3)
            first=self.create(server)  # No carrier request has been accepted or answered.
            a=self.carrier(stack,server);inv=a.read();require(inv[0].startswith('INVITE sips:+12025550143@'),'INVITE')
            require(inv[1].get('content-type')=='application/sdp' and b'RTP/SAVP 111 0 8' in inv[2], 'initial media offer on busy path')
            try:self.attach(stack,first,'beta')
            except websocket.WebSocketBadStatusException as exc:require(exc.status_code==404,f'foreign observer HTTP {exc.status_code}')
            else:raise AssertionError('foreign client observed session')
            watching=self.attach(stack,first)
            a.response(inv,'180 Ringing');ring=self.event(watching,first,'transport.ringing')
            a.response(inv,'486 Busy Here');require(a.read()[0].startswith('ACK '),'failed call ACK')
            failed=self.event(watching,first,'transport.failed')
            second=self.create(server)
            require(second!=first,'duplicate session')
            replay=self.attach(stack,first)
            require(self.event(replay,first,'transport.ringing')==ring and self.event(replay,first,'transport.failed')==failed,
                    'terminal replay changed across slot reuse')
            peer=self.carrier(stack,server);inv=peer.read()
            require(inv[1].get('content-type')=='application/sdp' and b'RTP/SAVP 111 0 8' in inv[2]
                    and b'a=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:' in inv[2], 'initial secure offer')
            live=self.attach(stack,second)
            peer.response(inv,'180 Ringing');self.event(live,second,'transport.ringing')
            udp=[stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM)) for _ in range(2)]
            for u in udp:u.bind((IP,0))
            offer=(f'v=0\r\no=- 1 1 IN IP4 {IP}\r\ns=carrier\r\nc=IN IP4 {IP}\r\nt=0 0\r\n'
                   f'm=audio {udp[0].getsockname()[1]} RTP/SAVP 111\r\na=rtpmap:111 OPUS/48000/2\r\n'
                   f'a=rtcp:{udp[1].getsockname()[1]} IN IP4 {IP}\r\na=crypto:7 AES_CM_128_HMAC_SHA1_80 inline:'
                   +base64.b64encode(secrets.token_bytes(30)).decode()+'\r\n').encode()
            contact=f'sips:phone@{IP}:{server.getsockname()[1]}'
            peer.response(inv,'183 Session Progress',extra={'Content-Type':'application/sdp'},body=offer)
            peer.response(inv,'200 OK',extra={'Contact':'<'+contact+'>','Content-Type':'application/sdp'},body=offer)
            ack=peer.read()
            require(ack[0].startswith('ACK '+contact) and not ack[2] and 'content-type' not in ack[1],'early offer acknowledged without a second SDP')
            offer_key = re.search(rb' inline:([^\r\n]+)',inv[2])[1]
            peer_key = re.search(rb' inline:([^\r\n]+)',offer)[1]
            require(len(base64.b64decode(offer_key,validate=True))==30 and peer_key!=offer_key,'independent directional keys')
            self.event(live,second,'transport.answered')
            with ThreadPoolExecutor(max_workers=1) as io:
                self.budget('public_requests')
                transfer=io.submit(self.post,f'/v1/live/sessions/{second}/refer',{'target_uri':'tel:+12025550145'},200)
                refer=peer.read();require(refer[0].startswith('REFER ') and refer[1]['refer-to']=='<tel:+12025550145>','REFER')
                peer.response(refer,'202 Accepted')
                peer.send('NOTIFY '+inv[1]['contact'].strip('<>')+' SIP/2.0',
                          {'Via':f'SIP/2.0/TLS {IP}:5061;branch=z9hG4bKsdk','To':ack[1]['from'],'From':ack[1]['to'],
                           'Call-ID':ack[1]['call-id'],'CSeq':'9 NOTIFY','Event':'refer;id='+refer[1]['cseq'].split()[0],
                           'Subscription-State':'terminated;reason=noresource','Content-Type':'message/sipfrag'},b'SIP/2.0 200 OK\r\n')
                require(peer.read()[0].startswith('SIP/2.0 200') and not transfer.result(8),'transfer result')
                self.budget('public_requests')
                hangup=io.submit(self.post,f'/v1/live/sessions/{second}/hangup',{},200)
                bye=peer.read();require(bye[0].startswith('BYE '),'hangup reached carrier')
                peer.response(bye,'200 OK');require(not hangup.result(8),'hangup result')
        self.same_model();self.core('chat-after-outbound');self.snapshot('final-drained')
        save(out/'business.json',dict(status='PASS',sessions=2,created_before_callee_reply=True,foreign_attach=404,
                                     calls=['INVITE-SDP/486/ACK','INVITE-SDP/183-SDP/200-SDP/ACK-empty/REFER/NOTIFY/BYE'],live_replay=True,
                                     core='42',http=self.http_rows,events=self.events))
def run():
    plan=read(out/'plan.json')
    require(subprocess.check_output(['ip','route','show','default']).strip()==b'' and
            [e['ifname'] for e in json.loads(subprocess.check_output(['ip','-j','address']))]==['lo']
            and sha('/etc/ssl/certs/ca-certificates.crt')==plan['carrier_ca'],'private carrier boundary')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    Stage(plan).run()
if __name__=='__main__':
    {'prepare':prepare,'run':run}[sys.argv[1]]()
