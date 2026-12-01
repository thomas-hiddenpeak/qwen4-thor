"""Check scoped inbound SIP accept and refer against a private carrier and a signed subscriber."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import time
import uuid

here = Path(__file__).resolve().parent
repo = here.parents[1]
host = repo.parents[2]
old = repo.parent / 'agent-history-sdk-src/build/live-call-sdk'
sys.path[:0] = [str(repo), str(here), str(repo/'build/realtime-sdk-calls'), str(old)]
from sip_reject_service_03 import Stage as Incoming
import issued_calls as ctl
from wire_cpu import client
from tools.serve_live import fixture_acceptance, worker_runtime
from tools.serve_live.test_sip_dialog import CarrierAudio
from tools.serve_live.test_sip_media import Codec
from tools.serve_live.test_sip_trunk import Peer
from tools.serve_realtime.transcription_acceptance import lifecycle
from tools.serve_recovery import journal
from tools.serve_service.package import read, save, sha, require
from tools.evalscope.nvml_process_query import verify_lease_samples

software = repo/'build/realtime-sdk-calls/software-media-01'
release = repo/'docs/evidence/serve-live-outbound-sip-20261201'
limits = dict(starts=1, ingress_starts=1, calls=12, sdk_requests=36, chats=1, controls=420, seconds=360)

def prepare(out):
    ctl.prepare(out,old/'issued-03/plan.json',host,release,software)
    plan=read(out/'plan.json')
    pub,service,workers=ctl.registered(host,release)
    for n,h in workers.items(): worker_runtime.check(service/'engine'/n,h)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    assert port not in [plan[k] for k in ('port','public_port','operations_port')]
    source_files=[here/n for n in ('controls.py','controls.mjs','wire_cpu.py','issued_incoming.py','incoming_namespace.sh','cpu-01/rows.json')]
    for n in ('sip_reject_service_03.py','sip_reject_sdk.py'):
        digest=hashlib.sha256(subprocess.check_output(['git','show','6be44aaca:docs/evidence/serve-sip-disposition-sdk-20261201/actors/'+n],cwd=repo)).hexdigest()
        assert digest==sha(old/n)
        source_files.append(old/n)
    assert len(read(here/'cpu-01/rows.json')['passed'])==48
    plan.update(schema='q4t-inner-carrier-sdk-accept-refer',limits=limits,sip_port=port,
                dual=True,sip_binary=str(service/'engine/q4t-live-sip'),sip_sha256=workers['q4t-live-sip'],
                local_hashes={str(n):sha(n) for n in source_files})
    save(out/'plan.json',plan)

class Stage(Incoming):
    limits=limits
    def extra_model_args(self):
        names=('q4t-live-webrtc','q4t-live-sip','q4t-sip-media')
        return super().extra_model_args()+fixture_acceptance.Stage.extra_model_args(self)+[
            '--live-worker-sha256',','.join(self.plan['workers'][n] for n in names)]

    def exchange(self,name,role,family,action,identity,body,expected):
        out=self.out
        reply=client(self.plan['sdks'][name],name,dict(base='https://127.0.0.1:'+str(self.plan['public_port'])+'/v1',
            ca=self.plan['tls']['certificate'],key=self.keys[role],node=self.plan['sdk_node'],role=role,
            family=family,action=action,id=identity,body=body,expected=expected))
        row=reply['row']
        assert reply['created'] is None and re.fullmatch(r'req-[0-9a-f]{32}',row['trace']) and row['trace'] not in self.seen
        self.seen.add(row['trace']);self.wire.append(row);save(out/'wire.json',self.wire)
        require(row['status']==expected,f"{name} {family} {action} {role} returned {row['status']} {row['error']} ({row['trace']})")
        return row['trace']

    def call(self,name,family,context):
        self.budget('calls')
        port=self.plan['sip_port']
        token=secrets.token_hex(12)
        with ExitStack() as stack:
            a=CarrierAudio();a.setUp();stack.callback(a.doCleanups)
            codec=Codec('OPUS',stack.callback)
            raw=stack.enter_context(socket.create_connection(('127.0.0.1',port),timeout=12))
            secure=stack.enter_context(context.wrap_socket(raw,server_hostname='server.test'))
            peer=Peer(secure,'127.0.0.1:'+str(port));stack.callback(peer.reader.close)
            offer=a.offer('OPUS').encode()
            peer.send('INVITE',token,body=offer,extra=b'Content-Type: application/sdp\r\n')
            tag=peer.response(180,'INVITE',token)
            ids,notices=self.incoming(token)
            handle=ids[family]
            if family=='live':
                body=dict(session=dict(type='live',model='qwen3.8-flash-next'))
            else:
                body=dict(type='realtime',model='qwen3.8-flash-next',audio=dict(input=dict(turn_detection=None)))
            self.budget('sdk_requests',2)
            foreign=self.exchange(name,'beta',family,'accept',handle,body,404)
            with ThreadPoolExecutor(max_workers=1) as requests:
                accepted=requests.submit(self.exchange,name,'alpha',family,'accept',handle,body,200)
                require(peer.response(200,'INVITE',token)==tag,'Carrier accept response lost its dialog')
                reply=a.read_answer(peer.body)
                require(' RTP/SAVP ' in reply and 'opus/48000' in reply.lower(),'No negotiated encrypted Opus audio')
                contact=re.search(r'(sips:[^> ]+)',peer.headers['contact'])[1]
                assert not accepted.done(),'Owner SDK finished before the carrier ACK'
                peer.send('ACK',token,to_tag=tag,branch=token+'ack',target=contact)
                owner=accepted.result(timeout=18)
                for seq in range(4):
                    header=struct.pack('!BBHII',128,111,seq,32000+seq*960,0x11334455)
                    a.rtp.sendto(a.send.protect(header+codec.encode(bytes(1920))),a.target)
                traces=[foreign,owner]
                if family=='realtime':
                    self.budget('sdk_requests',2)
                    target={'target_uri':'tel:+12025550143'}
                    traces.append(self.exchange(name,'beta',family,'refer',handle,target,404))
                    refer=requests.submit(self.exchange,name,'alpha',family,'refer',handle,target,200)
                    headers=peer.dialog_request('REFER',token,tag)
                    require(headers[b'refer-to']==b'<tel:+12025550143>','Mismatched carrier target')
                    subscription='refer;id='+headers[b'cseq'].split()[0].decode()
                    peer.reply_dialog(headers,202)
                    peer.transfer_notify(token,tag,contact,2,subscription,'terminated','SIP/2.0 200 OK\r\n')
                    traces.append(refer.result(timeout=18))
                branch=token+'end'
                peer.send('BYE',token,to_tag=tag,branch=branch,seq=3,target=contact)
                peer.response(200,'BYE',token,branch=branch,seq=3)
        return dict(sdk=name,family=family,transaction=token,handles=ids,notifications=notices,
            traces=traces,invite=[180,200,'ACK'],srtp_opus=True,carrier_packets=4,
            transfer=[202,'NOTIFY',200] if family=='realtime' else [],bye=200)

    def business(self):
        self.health(0);self.snapshot('before')
        context=ssl.create_default_context(cafile=self.ca[0]);context.load_cert_chain(*self.carrier)
        self.seen,self.wire=set(),[]
        cases=[]
        for name in ctl.CLIENTS:
            for family in ('live','realtime'):
                cases.append(self.call(name,family,context));save(self.out/'cases.json',cases)
                self.snapshot('after-'+name+'-'+family)
        health=self.health(24)
        assert health['transfers_answered']==6 and health['transfers_failed']==health['transfers_unknown']==0
        self.core('after-incoming');self.snapshot('final-drained')
        assert len(self.seen)==36
        save(self.out/'business.json',dict(status='PASS',wire_sha256=sha(self.out/'wire.json'),cases_sha256=sha(self.out/'cases.json'),chat='42',onward_answered=6))

def verify(out,lease):
    exit_info=read(lease/'exit.json')
    samples=[json.loads(line) for line in (lease/'nvml-queries.jsonl').read_text().splitlines()]
    verify_lease_samples(exit_info,samples)
    assert exit_info['status']=='COMPLETED' and exit_info['child_returncode']==0 and exit_info['lease_inherited_by_child']
    assert {pid for s in samples for pid in s['pids']}=={read(out/'model-identity.json')['pid']}
    p,stats,clean,biz=[read(out/n) for n in ('plan.json','result.json','cleanup.json','business.json')]
    pub,issued,workers=ctl.registered(host,release)
    assert p['publication']==pub['publication_revision']==640 and p['binary_sha256']==pub['engine']
    assert all(sha(n)==h for field in ('protected','local_hashes') for n,h in p[field].items())
    assert all(stats['counts'][n]==v for n,v in limits.items() if n not in ('controls','seconds'))
    assert stats['status']==biz['status']=='PASS' and stats['seconds']<limits['seconds'] and stats['default_unchanged']
    assert clean['model_exit']==0 and clean['ports_released'] and clean['lease_continuously_held'] and not clean['remaining']
    wire,cases=read(out/'wire.json'),read(out/'cases.json')
    assert len(cases)==12 and len(wire)==36 and len({r['trace'] for r in wire})==36
    assert len({c['handles'][f] for c in cases for f in ('live','realtime')})==24
    assert len({e['id'] for c in cases for e in c['notifications']})==24
    assert {t for c in cases for t in c['traces']}=={r['trace'] for r in wire}
    assert biz['wire_sha256']==sha(out/'wire.json') and biz['cases_sha256']==sha(out/'cases.json') and biz['onward_answered']==6
    assert read(out/'after-incoming.wire')['choices'][0]['message']['content'].strip()==biz['chat']=='42'
    save(out/'review.json',dict(status='PASS',revision=640,engine=pub['engine'],manifest=pub['primary'],workers=workers,
        counts=stats['counts'],seconds=round(stats['seconds'],3),monitor_samples=len(samples),ports_released=True,
        default_unchanged=True,protected_files=len(p['protected']),lease_sha256=sha(lease/'exit.json'),**{k:v for k,v in biz.items() if k!='status'}))

if __name__=='__main__':
    action,tag=sys.argv[1:]
    assert re.fullmatch(r'incoming-[0-9]{2}',tag) and Path.cwd().resolve()==repo
    out=here/tag
    if action=='prepare':prepare(out)
    elif action=='verify':verify(out,repo/'.q4t-work'/('issued-'+tag)/'lease')
    else:
        assert action=='run'
        p=read(out/'plan.json');pub,current,workers=ctl.registered(host,release)
        assert p['binary']==str(current/'engine/q4t') and p['binary_sha256']==pub['engine'] and p['workers']==workers
        assert all(sha(n)==h for n,h in p['local_hashes'].items()) and p['sdk_node']==p['node'] and sha(p['node'])==p['sdk_files'][p['node']]
        assert os.readlink('/proc/self/ns/net')!=p['host_netns'] and os.readlink('/proc/self/ns/mnt')!=p['host_mntns']
        assert not subprocess.check_output(['ip','route','show','default']).strip()
        os.environ.update(PATH=str(Path(p['node']).parent)+':'+os.environ['PATH'],Q4T_SERVICE_ID=str(uuid.uuid4()),
            Q4T_POLICY_PARENT_PID=str(os.getpid()),Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
        Stage(p).run()
