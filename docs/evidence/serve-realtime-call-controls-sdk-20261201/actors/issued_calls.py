"""Check the issued Realtime call resource, real data channels and scoped hangups with six stock SDKs."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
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
import uuid

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_live import responses_acceptance as live
from tools.serve_live import webrtc_media_acceptance as rtc
from tools.serve_live import worker_runtime
from tools.serve_realtime.ingress_fixture import certificate
from tools.serve_recovery import journal
from tools.serve_service.package import read, require, save, sha

LIMITS = dict(starts=1, ingress_starts=1, calls=6, sdk_requests=24, roundtrips=6,
              responses=1, chats=1, controls=160, seconds=380)
CLIENTS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
ACTORS = ('create_reader.py','create_reader.mjs','hangup_reader.py','hangup_reader.mjs')
SOURCES = ('tools/serve_live/webrtc_media_acceptance.py','tools/serve_live/responses_acceptance.py',
           'tools/serve_live/fixture_acceptance.py','tools/serve_live/worker_runtime.py',
           'tools/serve_realtime/ingress_fixture.py','tools/serve_realtime/transcription_acceptance.py')


def registered(host, release):
    public = read(release/'delivery.json')
    pub = public['publication']
    require(pub['status']=='PASS' and pub['desired']=='STOPPED' and pub['model_starts']==0,
            'Expected a stopped, accepted service registration')
    verify_registration(host/'build',pub)
    service = (host/'build/service').resolve(strict=True)
    engine = service/'engine'
    manifest = read(service/'manifest.json')
    inner = read(engine/'manifest.json')
    pins = inner['live_workers']['files']
    require(sha(service/'manifest.json')==pub['primary'] and sha(engine/'manifest.json')==manifest['engine_manifest_sha256']
            and sha(engine/'q4t')==inner['files']['q4t']==pub['engine'], 'Registered model engine differs')
    require(sha(service/'bin/q4t-ingress')==manifest['files']['bin/q4t-ingress'], 'Registered ingress differs')
    require(public['evidence_sha256']['packages.json']==sha(release/'packages.json') and
            read(release/'packages.json')['optional_media_package']['workers']==pins and
            all(sha(engine/name)==digest for name,digest in pins.items()), 'Issued media workers differ')
    require(read(host/'build/service-native-state/ledger.json')['state']['desired']=='STOPPED',
            'Deployment is no longer stopped')
    worker_runtime.check(engine/'q4t-live-webrtc',pins['q4t-live-webrtc'])
    return pub, service, pins


def check_plugins(directory):
    inventory = read(directory/'modules.json')
    files = {p.name for p in (directory/'plugins').iterdir()}
    require(set(inventory) == files and all(sha(directory/'plugins'/name)==row['sha256']
            for name,row in inventory.items()), 'Private audio fixture modules changed')
    return inventory


def prepare(out, sdk_plan, host, release, software):
    pub, service, pins = registered(host,release)
    seed = sdk_plan.parent
    plan = read(sdk_plan)
    require(set(plan['sdks'])==set(CLIENTS) and len(plan['protected'])==20,'Incomplete source SDK snapshot')
    require(all(Path(p).is_relative_to(host/'build') for p in plan['protected']), 'Unexpected protected location')
    check_plugins(software)
    out.mkdir(mode=0o700)
    tls = certificate(out/'tls')
    policy = read(seed/'client-policy.json')
    policy['gateway_token'] = secrets.token_hex(32)
    save(out/'client-policy.json',policy)
    (out/'client-policy.json').chmod(0o600)
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets: sock.bind(('127.0.0.1',0))
        internal, ops, external = [sock.getsockname()[1] for sock in sockets]
    names = [ROOT/name for name in SOURCES]+[HERE/name for name in (*ACTORS,'issued_calls.py')]
    plan.update(schema='q4t-issued-webrtc-sdk-call-controls-v1',scope='Private TLS and encrypted WebRTC call control',
        limits=LIMITS,output=str(out),binary=str(service/'engine/q4t'),binary_sha256=pub['engine'],
        ingress=str(service/'bin/q4t-ingress'),ingress_sha256=sha(service/'bin/q4t-ingress'),workers=pins,
        sdk_seed_sha256=sha(sdk_plan),host=str(host),release=str(release),publication=pub['publication_revision'],
        manifest=pub['primary'],delivery_sha256=sha(release/'delivery.json'),port=internal,operations_port=ops,
        public_port=external,tls=tls,tls_files={tls[k]:sha(tls[k]) for k in ('certificate','key')},
        client_policy_sha256=sha(out/'client-policy.json'),software=str(software),
        software_inventory_sha256=sha(software/'modules.json'),registry_seed_sha256=sha(software/'registry.bin'),
        namespace_sha256=sha(HERE/'issued_calls_namespace.sh'),cpu_sha256=sha(HERE/'cpu-proof.json'),
        host_netns=os.readlink('/proc/self/ns/net'),host_mntns=os.readlink('/proc/self/ns/mnt'),
        protected={path:sha(path) for path in plan['protected']},
        sources={str(path.relative_to(ROOT)):sha(path) for path in names},
        node=str(Path(shutil.which('node')).resolve(strict=True)),prior_attempts=[])
    plan['sdk_node'] = plan['node']
    plan['sdk_files'][plan['node']] = sha(plan['node'])
    for versions in plan['sdks'].values():
        require(Path(versions).exists(),'Missing installed SDK')
    save(out/'plan.json',plan)


class Stage(live.Stage):
    limits = LIMITS

    def extra_model_args(self):
        order = ('q4t-live-webrtc','q4t-live-sip','q4t-sip-media')
        return super().extra_model_args()+['--live-worker-sha256',','.join(self.plan['workers'][n] for n in order)]

    def sdk(self, sdk, action, role, **payload):
        self.budget('sdk_requests')
        installation = self.plan['sdks'][sdk]
        program = ([installation,'-I','-B',HERE/(action+'_reader.py')] if sdk.startswith('python-') else
                   [self.plan['node'],HERE/(action+'_reader.mjs'),installation])
        inputs = dict(sdk=sdk, base='https://127.0.0.1:'+str(self.plan['public_port'])+'/v1',
                      ca=self.plan['tls']['certificate'], key=self.keys[role], role=role, **payload)
        proc = subprocess.run(program,input=json.dumps(inputs),capture_output=True,text=True,timeout=18,
                  env={**os.environ,'NODE_EXTRA_CA_CERTS':inputs['ca'],'NO_PROXY':'*'})
        # stdout contains ephemeral ICE credentials only on successful creation.
        require(proc.returncode==0 and 0<len(proc.stdout)<120000,
                f'{sdk} {action} {role} client failed ({proc.returncode}), '+proc.stderr[-400:])
        row=json.loads(proc.stdout)
        require(row['sdk']==sdk and row['version']==sdk.split('-',1)[1] and
                row['lang']==('js' if sdk.startswith('node') else 'python') and
                re.fullmatch(r'req-[a-f0-9]{32}',row['trace']) and row['trace'] not in self.traces,
                'Unattributed or repeated SDK exchange')
        self.traces.add(row['trace'])
        return row

    def call(self, index, sdk):
        self.budget('calls')
        configured = index % 2 == 1
        initial = 'Project call for '+sdk
        configuration = dict(type='realtime',instructions=initial,output_modalities=['text'],
                             audio={'input':{'turn_detection':None}})
        with rtc.peer_offer('OPUS') as (peer, source, sink, channel, messages, offer, _):
            candidates = re.findall(r'^a=candidate:[^\r\n]+',offer,re.M)
            require(candidates and all(c.split()[4]=='127.0.0.1' for c in candidates),'Expected loopback ICE only')
            body = {'sdp':offer,**({'session':configuration} if configured else {})}
            creation=self.sdk(sdk,'create','alpha',offer=body)
            answer=creation.pop('answer')
            require(creation['status']==201 and creation['method']=='POST' and creation['path']=='/v1/realtime/calls'
                    and sha256(answer.encode()).hexdigest()==creation['reply_sha256'] and
                    answer.startswith('v=0') and 'a=fingerprint:' in answer,'Missing real SDP response')
            match = re.fullmatch(r'/v1/realtime/calls/(rtc_[A-Za-z0-9_-]+)',creation['location'])
            require(match and creation['content_type'].split(';')[0] == ('multipart/form-data' if configured
                    else 'application/sdp'),'Wrong call location or request encoding')
            call_id=match[1]
            require(call_id not in self.ids,'Repeated call id')
            self.ids.add(call_id)
            creation.update(action='create',role='alpha',query='',bytes=len(answer.encode()))
            self.wire.append(creation)
            rtc.accept_answer(peer,answer)
            def event(kind, begin=0, seconds=12):
                def poll():
                    require(len(messages)<2048,'Unbounded event stream')
                    for raw in list(messages)[begin:]:
                        item=json.loads(raw)
                        require(item['type']!='error','Call reported '+str(item.get('error',{}).get('code')))
                        if item['type']==kind: return item
                return rtc.wait_for(poll,kind,seconds)
            session=event('session.created')['session']
            require(session['type']=='realtime' and session['id'].startswith('sess_') and
                    (not configured or (session['instructions']==initial and session['output_modalities']==['text']
                    and session['audio']['input']['turn_detection'] is None)), 'Negotiated session differs')
            event('conversation.created')
            foreign=self.sdk(sdk,'hangup','beta',id=call_id,expected=404)
            self.wire.append(foreign)
            marker='Scoped owner '+sdk
            offset=len(messages)
            channel.send_string(json.dumps(dict(type='session.update',
                session=dict(type='realtime',instructions=marker,output_modalities=['text'],
                             audio={'input':{'turn_detection':None}}))))
            updated=event('session.updated',offset)['session']
            require(updated['id']==session['id'] and updated['instructions']==marker and
                    updated['output_modalities']==['text'] and updated['audio']['input']['turn_detection'] is None,
                    'The owning media channel did not survive the foreign control')
            self.budget('roundtrips')
            text=None
            if sdk=='python-3.55.1':
                self.budget('responses')
                offset=len(messages)
                channel.send_string(json.dumps(dict(type='conversation.item.create',item=dict(
                    type='message',role='user',content=[dict(type='input_text',text='What is 6 times 7? Reply with only the number.')]))))
                channel.send_string(json.dumps(dict(type='response.create',response=dict(max_output_tokens=32))))
                result=event('response.done',offset,55)['response']
                text=''.join(part['text'] for item in result['output'] if item['type']=='message'
                             for part in item['content'] if part['type']=='output_text').strip()
                require(result['status']=='completed' and text=='42','Incorrect business response over the data channel')
            owner=self.sdk(sdk,'hangup','alpha',id=call_id,expected=200)
            retired=self.sdk(sdk,'hangup','alpha',id=call_id,expected=404)
            self.wire.extend((owner,retired))
            return dict(sdk=sdk,id=call_id,session=session['id'],configured=configured,
                        initial_settings_accepted=True,protected_update=True,foreign=foreign['status'],
                        hangup=owner['status'],retired=retired['status'],application_reply=text,
                        ice_loopback_candidates=len(candidates),data_events=len(messages))

    def business(self):
        self.traces,self.ids,self.wire=set(),set(),[]
        self.snapshot('before')
        rtc.Gst.init(None)
        rows=[]
        for index,sdk in enumerate(CLIENTS):
            try: rows.append(self.call(index,sdk))
            finally:
                save(self.out/'sdk-wire.json',self.wire)
                save(self.out/'calls.json',rows)
        require(len(self.traces)==24 and len(self.ids)==6 and len({r['session'] for r in rows})==6,
                'Incomplete independent calls')
        self.same_model()
        self.snapshot('media-drained')
        self.core('after-webrtc')
        self.snapshot('final-drained')
        save(self.out/'business.json',dict(calls=rows,wire_sha256=sha(self.out/'sdk-wire.json'),
                                         chats=1,status='PASS'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','run'))
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--sdk-plan',type=Path)
    parser.add_argument('--host',type=Path)
    parser.add_argument('--release',type=Path)
    parser.add_argument('--software',type=Path)
    args=parser.parse_args()
    out=args.output.resolve()
    if args.action=='prepare':
        require(all((args.sdk_plan,args.host,args.release,args.software)),'Missing release input')
        prepare(out,args.sdk_plan.resolve(),args.host.resolve(),args.release.resolve(),args.software.resolve())
        return
    plan=read(out/'plan.json')
    pub, service, pins=registered(Path(plan['host']),Path(plan['release']))
    require(plan['schema']=='q4t-issued-webrtc-sdk-call-controls-v1' and plan['workers']==pins and
            plan['publication']==pub['publication_revision'] and plan['manifest']==pub['primary']
            and plan['binary']==str(service/'engine/q4t') and plan['ingress']==str(service/'bin/q4t-ingress')
            and sha(Path(plan['release'])/'delivery.json')==plan['delivery_sha256'],'Issued identities changed')
    software=Path(plan['software'])
    inventory=check_plugins(software)
    system=Path('/usr/lib/aarch64-linux-gnu/gstreamer-1.0')
    require(subprocess.run(['mountpoint','-q',system]).returncode==0 and
            {v.name for v in system.iterdir()}==set(inventory) and
            all(sha(system/name)==row['sha256'] for name,row in inventory.items()),'Expected private software plugin mount')
    require(subprocess.check_output(['ip','route','show','default']).strip()==b'' and
            [row['ifname'] for row in json.loads(subprocess.check_output(['ip','-j','address']))]==['lo'] and
            os.readlink('/proc/self/ns/net')!=plan['host_netns'] and
            os.readlink('/proc/self/ns/mnt')!=plan['host_mntns'], 'Expected private loopback network')
    require(sha(software/'registry.bin')==plan['registry_seed_sha256'] and
            sha(software/'modules.json')==plan['software_inventory_sha256'] and
            sha(HERE/'issued_calls_namespace.sh')==plan['namespace_sha256'] and
            sha(HERE/'cpu-proof.json')==plan['cpu_sha256'],'Media fixture changed')
    registry=out/'registry.bin'
    shutil.copyfile(software/'registry.bin',registry)
    os.environ.update(GST_PLUGIN_PATH_1_0=str(software/'plugins'),GST_PLUGIN_SYSTEM_PATH_1_0='',
                      GST_REGISTRY_1_0=str(registry),GST_REGISTRY_UPDATE='no',
                      Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    Stage(plan).run()


if __name__=='__main__':
    main()
