"""Prepare and run one bounded SIP business check after stopped rev638 registration."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid

here=Path(__file__).resolve().parent
repo=here.parents[1]
work=repo.parent
root=work.parents[1]
credential=work/"realtime-credential-contract-src/build/credential-delivery"
sys.path[:0]=[str(repo),str(here)]
from tools.serve_live import responses_acceptance as live
from tools.serve_recovery import journal
from tools.serve_realtime.ingress_fixture import certificate
from tools.serve_service.package import read, save, sha
from sip_reject_service_03 import Stage as PriorStage

class Stage(PriorStage):
    def model_command(self):
        files=read(issued/'engine/manifest.json')['live_workers']['files']
        pins=','.join(files[name] for name in ('q4t-live-webrtc','q4t-live-sip','q4t-sip-media'))
        return super().model_command()+['--live-worker-sha256',pins]

issued=work/"realtime-credential-primary-02/bundle"
prior=root/".q4t-work/serve-live-20261123/sip-realtime-business-01"
out=here/"issued-03"
lease=repo/".q4t-work/sip-rejection-sdk-lease-03"

def sources():
    return {str(p.relative_to(repo)):sha(p) for p in (
        *(here/n for n in ('sip_reject_reader.py','sip_reject_reader.mjs','sip_reject_sdk.py','sip_reject_service.py','device-sequence.py','device-sequence-02.py','device-sequence-03.py','sip_reject_service_03.py','runtime-dependency/probe.py')),
        *(repo/'tools/serve_live'/n for n in ('sip_reject_acceptance.py','sip_webhook_peer.mjs','test_sip_trunk.py')),
        repo/'tools/serve_realtime/transcription_acceptance.py',repo/'tools/serve_realtime/ingress_fixture.py',
        repo/'tools/serve_recovery/usage_control.py',repo/'tools/serve_recovery/quota_control.py')}

def qualify_inputs():
    baseline=read(prior/'plan.json')
    evidence=read(here/'cpu-transport.json')
    assert evidence['exchanges']==36 and evidence['issued_requests']==0 and len(evidence['controls'])==6
    manifest=read(issued/'manifest.json');engine=read(issued/'engine/manifest.json')
    packages=read(credential/'packages.json')
    assert packages['primary']['manifest']==sha(issued/'manifest.json')
    assert sha(issued/'engine/manifest.json')==manifest['engine_manifest_sha256']
    assert sha(issued/'engine/q4t')==engine['files']['q4t'] and sha(issued/'bin/q4t-ingress')==manifest['files']['bin/q4t-ingress']
    workers=engine['live_workers']
    assert workers['engine_sha256']==engine['files']['q4t'] and set(workers['files'])=={'q4t-live-webrtc','q4t-live-sip','q4t-sip-media'}
    for n,h in workers['files'].items():
        assert sha(issued/'engine'/n)==h
    baseline['model_assets']=live.current_model_assets(baseline['model'],baseline['model_assets'])
    assert baseline['model']==engine['model_dir']
    for n,h in baseline['asr_assets'].items():assert sha(Path(baseline['asr_directory'])/n)==h
    sdk_paths=read(here.parent/'video-character-sdk/device-plan.json')['sdks']
    assert len(sdk_paths)==6
    for lang,p in sdk_paths.items():
        assert Path(p).is_file() if lang.startswith('python-') else (Path(p)/'package.json').is_file()
    for n,h in baseline['sdk_files'].items():assert sha(Path(n))==h
    for row in baseline['clips'].values():
        assert sha(Path(row['path']))==row['sha256'] and sha(Path(row['source']))==row['source_sha256']
    # Source audio and historical sibling programs are only preflight inputs, not a fresh audio acceptance.
    return baseline,manifest,engine,sdk_paths

def prepare():
    p,m,e,sdks=qualify_inputs()
    registration=read(credential/'issued.json')
    assert registration['status']=='PASS' and registration['publication_revision']==638 and registration['desired']=='STOPPED'
    assert registration['primary']==sha(issued/'manifest.json')==sha(root/'build/service/manifest.json')
    assert registration['engine']==e['files']['q4t']==sha(root/'build/q4t')
    assert not out.exists() and not lease.exists()
    out.mkdir(mode=0o700)
    policy=read(prior/'client-policy.json')
    policy['gateway_token']=secrets.token_hex(32)
    for client in policy['clients']:
        client.update(requests_per_minute=240,tokens_per_minute=65536)
    save(out/'client-policy.json',policy)
    (out/'client-policy.json').chmod(0o600)
    tls=certificate(out/'tls')
    with ExitStack() as reserved:
        ports=[reserved.enter_context(socket.socket()) for _ in range(4)]
        for s in ports:s.bind(('127.0.0.1',0))
        port,ops,public,sip=(s.getsockname()[1] for s in ports)
    files=read(here.parent/'video-character-sdk/device-plan.json')['protected_paths']
    protected={str(root/n):sha(root/n) for n in files}
    assert len(protected)==20
    p.update(schema='q4t-issued-sdk-sip-reject-v1',limits=Stage.limits,output=str(out),
             port=port,operations_port=ops,public_port=public,sip_port=sip,dual=True,
             binary=str(issued/'engine/q4t'),binary_sha256=e['files']['q4t'],
             sip_binary=str(issued/'engine/q4t-live-sip'),sip_sha256=e['live_workers']['files']['q4t-live-sip'],
             ingress=str(issued/'bin/q4t-ingress'),ingress_sha256=m['files']['bin/q4t-ingress'],
             tls=tls,tls_files={tls[k]:sha(Path(tls[k])) for k in ('certificate','key')},
             client_policy_sha256=sha(out/'client-policy.json'),sources=sources(),protected=protected,
             sdks=sdks,publication=638,package_sha256=registration['primary'],
             source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip())
    save(out/'plan.json',p)

def run():
    plan=read(out/'plan.json')
    assert plan['sources']==sources() and plan['package_sha256']==sha(issued/'manifest.json')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),
                      Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    Stage(plan).run()

def execute():
    cpu=(here/'runtime-dependency/ack-order-cpu.log').read_text()
    assert 'Ran 2 tests' in cpu and cpu.rstrip().endswith('OK')
    subprocess.run([sys.executable,'-B',here/'runtime-dependency/probe.py'],check=True,timeout=12)
    prepare()
    protector=root/'tools/evalscope/gpu_exclusive.py'
    with (here/'issued-leased-03.log').open('xb') as log:
        subprocess.run([sys.executable,'-B',protector,'--output',lease,'--compute-backend','nvml',
                        '--inherit-lease','--',sys.executable,'-B',Path(__file__),'run'],
                       cwd=root,stdout=log,stderr=log,check=True,timeout=600)
    record=read(out/'result.json');guard=read(lease/'exit.json');calls=read(out/'calls.json')
    assert record['status']=='PASS' and record['default_unchanged']
    assert record['counts']['starts']==record['counts']['ingress_starts']==record['counts']['chats']==1
    assert record['counts']['calls']==12 and record['counts']['sdk_requests']==36 and record['seconds']<420
    assert guard['status']=='COMPLETED' and guard['child_returncode']==0 and guard['lease_inherited_by_child']
    qs=[json.loads(row) for row in (lease/'nvml-queries.jsonl').read_text().splitlines()]
    assert qs and all(row.get('status')=='OK' for row in qs)
    assert len(calls['cases'])==12 and calls['chat']=='42'
    plan=read(out/'plan.json')
    for k in ('port','operations_port','public_port','sip_port'):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('127.0.0.1',plan[k]))
    assert all(sha(Path(n))==h for n,h in plan['protected'].items())
    save(here/'issued-verified.json',dict(status='PASS',issued=638,starts=1,chats=1,requests=36,
         calls=12,physical_disposition=486,healthy_nvml_samples=len(qs),
         wire_sha256=sha(out/'calls.json'),environment_sha256=sha(lease/'exit.json'),ports_free=True))

if __name__=='__main__':
    if sys.argv[1:]==['check-inputs']:
        p,_,e,s=qualify_inputs()
        print('Sealed inputs:',e['files']['q4t'],len(s),'SDKs,',len(p['model_assets']),'read-only model assets')
    elif sys.argv[1:]==['execute']:execute()
    elif sys.argv[1:]==['run']:run()
    else:raise SystemExit('check-inputs | execute | run')
