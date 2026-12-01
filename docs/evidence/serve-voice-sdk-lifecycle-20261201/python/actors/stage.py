"""Bounded registered custom voice lifecycle for six stock SDKs on private native TLS."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import uuid

import capture_exchange as capture

repo = capture.repo
work = repo.parent
host = work.parents[1]
ref = work / 'web-preview-search-src'
stage = Path(__file__).resolve().parent
evidence = ref / 'docs/evidence/serve-web-preview-content-20261201'
voice_cpu = repo / 'docs/evidence/serve-voice-sdk-lifecycle-20261201/cpu-accept.json'
seed = capture.original / 'build/issued-batch-sdks/stage-02/plan.json'
voice = host / '.q4t-work/serve-custom-voices-20261118/voice-sdk-tls-01/plan.json'
from tools.serve_audit import voice_lifecycle_business as business
from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_realtime import transcription_acceptance as base
from tools.serve_realtime.ingress_fixture import certificate
from tools.serve_recovery import journal
from tools.serve_recovery.bundle import file_identity
from tools.serve_service import package

read, save, sha, require = package.read, package.save, package.sha, package.require
limits = dict(starts=1, ingress_starts=1, sdk_requests=54, chats=1, controls=500, seconds=450)
schema = 'q4t-registered-voice-lifecycle-sdk-v1'


def git(directory, *args):
    return subprocess.check_output(['git', *args], cwd=directory, text=True).strip()


def service_inputs(service):
    receipts = read(evidence/'packages.json')
    managed = read(evidence/'managed.json')
    require(managed['status']=='PASS' and managed['packages_sha256']==sha(evidence/'packages.json'),
            'Missing managed acceptance for this exact package')
    outer = read(service/'manifest.json')
    engine = service/'engine'
    inner = read(engine/'manifest.json')
    pins = receipts['roles']['primary']
    require(pins['manifest']==sha(service/'manifest.json')==managed['roles']['primary']['manifest']
            and pins['engine']==sha(engine/'q4t')==inner['files']['q4t']
            and pins['entry']==sha(service/'bin/q4t-ingress')==outer['files']['bin/q4t-ingress']
            and outer['engine_manifest_sha256']==sha(engine/'manifest.json'),
            'Sealed or registered core/ingress identity differs')
    for file in ('source/tools/serve_service/package.py','client-policy.json'):
        require(sha(engine/file)==inner['files'][file], 'Packaged input differs: '+file)
    settings=inner['settings']
    dirs = read(voice)['http']['directories']
    asr = settings['native_asr']
    for k, selected in [('tts',settings['native_tts']),('base',settings['native_tts_base']),
                        ('asr',asr),('speaker',asr['speaker']),('vad',asr['vad'])]:
        require(selected['directory']==dirs[k], 'Voice model identity differs: '+k)
    require(settings['native_tts']['limits']==settings['native_tts_base']['limits']
            and settings['native_tts_base']['limits']['max_frames']==200
            and asr['limits']['max_output_tokens']==1024 and asr['speaker']['limits']['max_windows']==8,
            'Packaged speech limits differ')
    return outer, inner, pins


def registered():
    pub = read(evidence/'delivery.json')['publication']
    require(pub['status']=='PASS' and pub['desired']=='STOPPED' and pub['model_starts']==0,
            'Expected stopped verified publication')
    verify_registration(host/'build',pub)
    require(read(host/'build/service-native-state/ledger.json')['state']['desired']=='STOPPED',
            'Deployment is no longer stopped')
    service=(host/'build/service').resolve(strict=True)
    outer,inner,pins=service_inputs(service)
    require(pub['primary']==pins['manifest'] and pub['engine']==pins['engine']
            and pub['fallback']==read(evidence/'packages.json')['roles']['fallback']['manifest'],
            'Publication does not contain this qualified pair')
    return pub, service, outer, inner, pins


def command(service, inner, out, ports):
    args = package.command(service/'engine',inner,state_directory=out)
    require(args.count('--object-store-dir')==1 and
            args[args.index('--object-store-dir')+1]==str(out/'application-objects'),
            'The voice test requires an isolated application state directory')
    for flag, value in (('--port',ports[0]),('--operations-port',ports[1]),
                        ('--client-policy-file',out/'client-policy.json')):
        require(args.count(flag)==1, 'Missing packaged argument: '+flag)
        args[args.index(flag)+1] = str(value)
    return args


def ports():
    with ExitStack() as stack:
        result=[]
        for _ in range(3):
            sock=stack.enter_context(socket.socket())
            sock.bind(('127.0.0.1',0))
            result.append(sock.getsockname()[1])
    return result


def clips():
    result={}
    for name, row in read(voice)['clips'].items():
        path=Path(row['path'])
        require(sha(path)==row['sha256'],'Recording changed: '+name)
        result[name]=dict(path=str(path),sha256=row['sha256'],source=str(path),source_sha256=row['sha256'])
    require(set(result)=={'sample','consent','negated','different'}
            and len({x['sha256'] for x in result.values()})==4, 'Missing independent recordings')
    return result


def software_sources():
    common=[stage/'stage.py',stage/'namespace.sh',stage/'capture_business.py',stage/'voice_lifecycle_receipt.py',
            Path(capture.__file__),voice_cpu,
            repo/'tools/native_tts/voice_sdk.mjs',repo/'tools/native_tts/voice_sdk.py',
            repo/'tools/serve_protocol/sdk.mjs',Path(business.__file__),
            repo/'tools/evalscope/gpu_exclusive.py',
            repo/'tools/evalscope/nvml_process_query.py']
    for module in list(sys.modules.values()):
        source = getattr(module,'__file__',None)
        if source:
            file=Path(source).resolve()
            if any(file.is_relative_to(r/'tools') for r in (repo,capture.original)) and file.suffix=='.py':
                common.append(file)
    return {str(path):sha(path) for path in sorted(set(common))}



def asset_identities(fixture):
    verified={}
    for kind, files in fixture['auxiliary_assets'].items():
        directory=Path(fixture['directories'][kind])
        for relative, expected in files.items():
            path=directory/relative
            require(not Path(relative).is_absolute() and '..' not in Path(relative).parts,
                    'Unexpected audio asset location')
            identity=file_identity(path)
            require(identity['size']==expected['bytes'] and sha(path)==expected['sha256']
                    and identity==file_identity(path), 'Audio asset differs: '+relative)
            verified[str(path)]=identity
    return verified


def prepare(out):
    pub,service,outer,inner,pins=registered()
    plan=read(seed)
    fixture=read(voice)['http']
    require(set(plan['sdks'])==set(business.CLIENTS) and plan['model_assets']==outer['model_assets']
            and plan['model']==inner['model_dir'] and len(plan['protected'])==20,
            'Model inventory, SDK inventory or protected files differ')
    expected=software_sources()
    for file, identity in read(voice_cpu)['sources'].items():
        require(sha(repo/file)==identity,'CPU-verified source changed: '+file)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    private_ports=ports()
    tls=certificate(out/'tls')
    policy=read(seed.parent/'client-policy.json')
    policy['gateway_token']=secrets.token_hex(32)
    for client in policy['clients']:
        client.update(max_prompt_tokens=8192,max_output_tokens=8192,tokens_per_minute=200000)
    save(out/'client-policy.json',policy)
    require(set(client['id'] for client in policy['clients'])=={'alpha','beta','gamma'},
            'Expected three private acceptance identities')
    require(all(Path(path).is_relative_to(host/'build') for path in plan['protected']),
            'Unexpected protected file')
    node = Path(plan['sdk_node'])
    require(node.resolve().is_file() and node.is_absolute(),'Missing actual pinned Node')
    expected[str(node)] = sha(node)
    used = ('model','model_assets','sdk_files','sdks','sdk_node','asr_directory','asr_assets','expected')
    frozen={k:plan[k] for k in used}
    frozen.update(schema=schema, limits=limits, output=str(out), host_netns=os.readlink('/proc/self/ns/net'),
        binary=str(service/'engine/q4t'), binary_sha256=pins['engine'],
        ingress=str(service/'bin/q4t-ingress'), ingress_sha256=pins['entry'],
        port=private_ports[0], operations_port=private_ports[1], public_port=private_ports[2],
        publication=pub['publication_revision'], manifest=pins['manifest'], inner=sha(service/'engine/manifest.json'),
        delivery_sha256=sha(evidence/'delivery.json'), cpu_sha256=sha(voice_cpu), sources=expected,
        prep_source=git(repo,'rev-parse','HEAD'), package_source=pins['source_commit'],
        clips=clips(), auxiliary_stat=asset_identities(fixture),
        tls=tls, tls_files={tls[k]:sha(tls[k]) for k in ('certificate','key')}, reused_core_before={},
        protected={path:sha(path) for path in plan['protected']}, client_policy_sha256=sha(out/'client-policy.json'),
        packaged_command=command(service,inner,out,private_ports),
        sdk_seed_sha256=sha(seed), fixture_plan_sha256=sha(voice))
    save(out/'plan.json',frozen)
    return frozen


class Stage(base.Stage):
    limits=limits

    def model_command(self):
        return self.plan['packaged_command']

    def business(self):
        self.snapshot('before')
        all_rows=[]
        summaries=[]
        traces=set()
        files={name:Path(entry['path']) for name,entry in self.plan['clips'].items()}
        descriptions={k:capture.describe(v) for k,v in files.items()}
        url='https://127.0.0.1:'+str(self.plan['public_port'])+'/v1'
        for index in (0, 1, 2, 3):
            sdk=business.CLIENTS[index]
            role,peer=(('alpha','beta') if index%2==0 else ('beta','alpha'))
            folder=self.out/sdk
            folder.mkdir(mode=0o700)
            def exchange(label, action, identity, fields, audio, status):
                clip=None
                if audio is not None:
                    if action=='transcribe':
                        clip=folder/'speech.wav'
                    else:
                        clip=next(file for file in files.values() if file.name==audio['file'])
                    require(capture.describe(clip)==audio,'Input differs from independently frozen recording')
                self.budget('sdk_requests')
                row=capture.exchange(folder,self.plan,url,self.plan['tls']['certificate'],
                                     self.keys[identity],sdk,label,identity,action,fields,clip,status)
                require(row['trace'] not in traces,'Reused trace across SDKs')
                traces.add(row['trace'])
                if action=='speech' and status==200:
                    os.link(folder/(label+'.wire'),folder/'speech.wav')
                all_rows.append(row)
                save(self.out/'wire.json',all_rows)
                return row
            summary=business.scenario(sdk,index,role,peer,descriptions,exchange)
            summaries.append(summary)
            self.same_model()
            save(self.out/'clients.json',summaries)
            print(sdk,summary['requests'],'SDK exchanges, consent and voice removed',flush=True)
        require(len(traces)==self.limits['sdk_requests'] and len({s['voice'] for s in summaries})==4
                and len({s['consent'] for s in summaries})==4,'Voice identity, trace or call count differs')
        self.core('after-voices')
        self.snapshot('drained')
        save(self.out/'business.json',dict(status='PASS',sdk_requests=len(traces),clients=summaries,
            publication=self.plan['publication'], manifest=self.plan['manifest'], chat='42',
            wire_sha256=sha(self.out/'wire.json')))


def run(out):
    plan=read(out/'plan.json')
    pub,service,_,inner,pins=registered()
    require(plan['schema']==schema and plan['manifest']==pins['manifest']
            and plan['publication']==pub['publication_revision']
            and plan['delivery_sha256']==sha(evidence/'delivery.json')
            and plan['packaged_command']==command(service,inner,out,(plan['port'],plan['operations_port'])),
            'Prepared registration changed')
    require(all(file_identity(p)==identity for p,identity in plan['auxiliary_stat'].items()),
            'A frozen voice asset changed after preparation')
    links=json.loads(subprocess.check_output(['ip','-j','addr']))
    require(os.readlink('/proc/self/ns/net')!=plan['host_netns'] and [x['ifname'] for x in links]==['lo']
            and not subprocess.check_output(['ip','route','show','default']).strip(),'Private loopback required')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    with base.lifecycle.child_subreaper():
        Stage(plan).run()


def sealed():
    service=(work/'preview-search-primary-01/bundle').resolve(strict=True)
    outer,inner,pins=service_inputs(service)
    require(outer['model_assets']==read(seed)['model_assets'],'Frozen main model inventory differs')
    require(read(voice_cpu)['tls_requests']==60,'Missing targeted client proof')
    args=command(service,inner,repo/'.q4t-work/voice-offline-preview',(12133,12134))
    require('--tts-base-model-dir' in args and '--speaker-model-dir' in args
            and '--vad-model-dir' in args,'Voice baseline configuration is incomplete')
    print('Validated sealed package, immutable recordings and client sources; zero GPU actions.',
          pins['manifest'],len(clips()),len(software_sources()),flush=True)


if __name__=='__main__':
    if sys.argv[1:] == ['sealed']:
        sealed()
    else:
        op,tag=sys.argv[1:]
        require(re.fullmatch(r'stage-[0-9]{2}',tag),'Invalid stage tag')
        out=repo/'.q4t-work'/('issued-voice-sdk-'+tag)
        if op=='prepare':
            prepare(out)
        else:
            require(op=='run','Unknown action')
            run(out)
