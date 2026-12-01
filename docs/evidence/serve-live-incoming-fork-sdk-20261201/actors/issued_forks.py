"""Fork a genuine recorded project lookup into a separate WebRTC session for each installed SDK."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

here=Path(__file__).resolve().parent
repo=here.parents[1]
host=repo.parents[2]
sdk=repo/'build/realtime-sdk-calls'
sys.path.insert(0,str(sdk))
sys.path.insert(0,str(here))
assert Path.cwd()==repo
import issued_calls as ctl
from wire_cpu import client
from tools.serve_live import recording_acceptance
from tools.serve_realtime.transcription_acceptance import lifecycle
from tools.serve_service.package import read, save, sha, require
from tools.serve_recovery import journal
from tools.evalscope.nvml_process_query import verify_lease_samples

limits=dict(starts=1,ingress_starts=1,forks=6,sdk_requests=12,closed_children=6,chats=1,controls=160,seconds=320)
store=host/'.q4t-work/serve-live-20261123/fork-state-business-01'
old=store.parent/'fork-child-business-03'
software=sdk/'software-media-01'
def hashes(p):return {f.name:sha(f) for f in p.iterdir() if f.is_file()}
def inputs():
    previous=read(old/'plan.json')
    assert read(old/'result.json')['status']=='PASS' and read(old/'acceptance.json')['environment']
    assert Path(previous['source_directory'])==store and previous['source_hashes']==hashes(store/'objects')
    original=read(store/'sdk.json')
    assert recording_acceptance.inspect_fork_state(store,original)['answer']==previous['answer']=='rev426'
    identity=original['recording']['id']
    assert identity==previous['source_id'] and re.fullmatch(r'live_[0-9a-f]{32}',identity)
    return identity,previous['source_hashes']
def prepare(out):
    identity,files=inputs()
    ctl.prepare(out,repo.parent/'agent-history-sdk-src/build/live-call-sdk/issued-03/plan.json',host,
                repo/'docs/evidence/serve-live-outbound-sip-20261201',software)
    plan=read(out/'plan.json')
    shutil.copytree(store/'objects',out/'objects')
    assert hashes(out/'objects')==files
    actors=('issued_forks.py','controls.py','controls.mjs','wire_cpu.py','fork_namespace.sh')
    names=[here/k for k in actors]+[here/'cpu-01/rows.json',old/'plan.json',old/'acceptance.json',store/'sdk.json']
    plan.update(schema='q4t-six-stock-sdk-recorded-live-forks',limits=limits.copy(),source_id=identity,
        original_objects=files,local_hashes={str(n):sha(n) for n in names})
    previous=read(here/'fork-02/forks.json')
    assert len(previous)==1 and previous[0]['sdk']=='python-2.8.1'
    plan['target_versions']=[n for n in ctl.CLIENTS if n!=previous[0]['sdk']]
    plan['retained_success']={n:sha(here/'fork-02'/n) for n in ('wire.json','forks.json','cleanup.json','result.json')}
    save(out/'plan.json',plan)
class Stage(ctl.Stage):
    limits=limits
    def extra_model_args(self):
        return super().extra_model_args()+['--live-recordings']

    def fork(self,name):
        self.budget('forks')
        with ctl.rtc.peer_offer('OPUS') as (peer,_,_,channel,messages,offer,_):
            candidates=re.findall(r'^a=candidate:[^\r\n]+',offer,re.M)
            require(candidates and all(c.split()[4]=='127.0.0.1' for c in candidates),'Local-only ICE')
            config=dict(store=False,client=dict(data_channel=dict(allowed_client_events=['session.close'],
                allowed_server_events=[dict(type=t) for t in ('session.started','error','session.closed')])))
            body=dict(transport=dict(type='webrtc',sdp=offer),session=config)
            url='https://127.0.0.1:'+str(self.plan['public_port'])+'/v1'
            def request(role,code):
                self.budget('sdk_requests')
                reply=client(self.plan['sdks'][name],name,dict(base=url,ca=self.plan['tls']['certificate'],
                    key=self.keys[role],role=role,node=self.plan['sdk_node'],id=self.plan['source_id'],body=body,expected=code,family='live',action='fork'))
                row=reply['row']
                assert row['path']=='/v1/live/sessions/'+self.plan['source_id']+'/fork'
                assert row['trace'] not in self.seen and re.fullmatch(r'req-[a-f0-9]{32}',row['trace'])
                self.seen.add(row['trace']);self.wire.append(row)
                save(self.out/'wire.json',self.wire)
                require(row['status']==code,
                        f"{name} {role} got {row['status']} {row['error']} ({row['trace']})")
                return reply
            denied=request('beta',404)
            assert denied['created'] is None and denied['row']['error']=='object_not_found'
            ok=request('alpha',201)
            response=ok['created'];child=response['session']['id']
            assert self.plan['source_id']!=child and child not in self.children and re.fullmatch(r'live_[a-f0-9]{32}',child)
            self.children.add(child)
            assert response['transport']['type']=='webrtc' and 'a=fingerprint:sha-256' in response['transport']['sdp'].lower()
            ctl.rtc.accept_answer(peer,response['transport']['sdp'])
            def event(kind):
                def probe():
                    require(len(messages)<256,'Unexpected volume of fork events')
                    return next((e for e in map(json.loads,list(messages)) if e['type']==kind),None)
                return ctl.rtc.wait_for(probe,kind,12)
            session=event('session.started')['session']
            assert session['id']==child and session['client']==config['client'] and session['store'] is False
            marker=uuid.uuid4().hex
            channel.send_string(json.dumps(dict(type='session.input_audio.mute',event_id=marker)))
            forbidden=event('error')
            assert forbidden['client_event_id']==marker and forbidden['error']['code']=='live_client_event_forbidden'
            channel.send_string(json.dumps(dict(type='session.close',event_id='end-'+marker)))
            terminal=event('session.closed');assert terminal['session']['id']==child
            self.budget('closed_children')
            return dict(sdk=name,source=self.plan['source_id'],child=child,secure_data_channel=True,
                successful_events=['session.started','error','session.closed'],permission=forbidden['error']['code'],
                foreign=denied['row']['trace'],owner=ok['row']['trace'],loopback_candidates=len(candidates))
    def wait_release(self,name):
        key='q4t_client_requests_active{client="alpha",lane="realtime"}'
        end=time.monotonic()+15
        samples=[]
        while time.monotonic()<end:
            self.same_model()
            status,raw=self.http('/metrics')
            require(status==200,'Missing server occupancy metrics')
            values=lifecycle.parse_metrics(raw)
            counts={k:values[k] for k in (key,'q4t_active_chats','q4t_realtime_sessions','q4t_realtime_host_reserved_bytes','q4t_seq_slots_free')}
            samples.append(counts)
            save(self.out/(name+'-release.json'),samples)
            if counts[key]==counts['q4t_active_chats']==counts['q4t_realtime_sessions']==counts['q4t_realtime_host_reserved_bytes']==0 and counts['q4t_seq_slots_free']==1:
                return
            time.sleep(.65)
        raise TimeoutError('Closed fork retained issued resources, see '+name+'-release.json')

    def business(self):
        self.wire=[];self.seen=set();self.children=set()
        self.snapshot('before');ctl.rtc.Gst.init(None)
        results=[]
        for name in self.plan['target_versions']:
            results.append(self.fork(name));save(self.out/'forks.json',results)
            self.wait_release(name)
        assert len(self.seen)==10 and len(self.children)==5
        self.snapshot('forks-drained')
        self.core('after-forks')
        self.snapshot('final-drained')
        assert hashes(store/'objects')==self.plan['original_objects']
        assert all(sha(self.out/'objects'/k)==h for k,h in self.plan['original_objects'].items())
        save(self.out/'business.json',dict(status='PASS',wire_sha256=sha(self.out/'wire.json'),
            forks_sha256=sha(self.out/'forks.json'),source_id=self.plan['source_id'],original='rev426',chat='42'))
def verify(out,lease):
    g=read(lease/'exit.json');samples=[json.loads(l) for l in (lease/'nvml-queries.jsonl').read_text().splitlines()]
    verify_lease_samples(g,samples)
    assert g['status']=='COMPLETED' and g['child_returncode']==0 and g['lease_inherited_by_child']
    plan=read(out/'plan.json')
    ids,files=inputs()
    assert plan['source_id']==ids and plan['original_objects']==files
    pub,service,pins=ctl.registered(host,repo/'docs/evidence/serve-live-outbound-sip-20261201')
    assert plan['publication']==pub['publication_revision']==640 and plan['binary_sha256']==pub['engine']
    assert plan['workers']==pins and plan['binary']==str(service/'engine/q4t')
    assert all(sha(n)==h for t in ('local_hashes','protected') for n,h in plan[t].items())
    assert {pid for s in samples for pid in s['pids']}=={read(out/'model-identity.json')['pid']}
    result,clean,biz=(read(out/n) for n in ('result.json','cleanup.json','business.json'))
    assert result['status']==biz['status']=='PASS' and result['default_unchanged'] and result['seconds']<limits['seconds']
    assert clean['model_exit']==0 and clean['ports_released'] and clean['lease_continuously_held'] and not clean['remaining']
    expected={k:n for k,n in limits.items() if k not in ('seconds','controls')}
    expected.update(forks=5,sdk_requests=10,closed_children=5)
    assert all(result['counts'][k]==n for k,n in expected.items())
    assert all(sha(here/'fork-02'/n)==h for n,h in plan['retained_success'].items())
    assert biz['wire_sha256']==sha(out/'wire.json') and biz['forks_sha256']==sha(out/'forks.json')
    wire=read(out/'wire.json'); forks=read(out/'forks.json')
    assert len(forks)==5 and len(wire)==10 and len({r['trace'] for r in wire})==10
    assert {f['sdk'] for f in forks}==set(plan['target_versions']) and len({f['child'] for f in forks})==5
    for i,f in enumerate(forks):
        pair=wire[2*i:2*i+2]
        assert f['source']==ids and f['child']!=ids and f['secure_data_channel'] and f['permission']=='live_client_event_forbidden'
        assert [(r['sdk'],r['role'],r['status'],r['trace']) for r in pair]==[(f['sdk'],'beta',404,f['foreign']),(f['sdk'],'alpha',201,f['owner'])]
        assert all(r['path']=='/v1/live/sessions/'+ids+'/fork' and r['action']=='fork' and r['method']=='POST' for r in pair)
        assert pair[0]['request_sha256']==pair[1]['request_sha256'] and pair[0]['reply_sha256']!=pair[1]['reply_sha256']
    assert read(out/'after-forks.wire')['choices'][0]['message']['content'].strip()==biz['chat']=='42'
    save(out/'review.json',dict(status='PASS',publication=640,engine=pub['engine'],manifest=pub['primary'],
        worker=pins['q4t-live-webrtc'],seconds=round(result['seconds'],3),counts=result['counts'],source_id=ids,
        source_objects=files,source_answer=biz['original'],ports_released=True,default_unchanged=True,
        monitor_samples=len(samples),lease_sha256=sha(lease/'exit.json'),wire_sha256=biz['wire_sha256'],
        forks_sha256=biz['forks_sha256'],chat='42',model_starts=1,protected_files=len(plan['protected'])))
if __name__=='__main__':
    tag=sys.argv[2];assert re.fullmatch(r'fork-[0-9]{2}',tag)
    out=here/tag
    if sys.argv[1]=='prepare':prepare(out)
    elif sys.argv[1]=='verify':verify(out,repo/'.q4t-work'/('issued-live-'+tag)/'lease')
    else:
        assert sys.argv[1]=='run'
        p=read(out/'plan.json')
        pub,service,pins=ctl.registered(host,repo/'docs/evidence/serve-live-outbound-sip-20261201')
        assert p['schema']=='q4t-six-stock-sdk-recorded-live-forks' and p['binary']==str(service/'engine/q4t')
        assert pub['engine']==p['binary_sha256'] and pins==p['workers']
        assert all(sha(n)==h for n,h in p['local_hashes'].items()) and inputs()==(p['source_id'],p['original_objects'])
        system=Path('/usr/lib/aarch64-linux-gnu/gstreamer-1.0')
        inventory=ctl.check_plugins(software)
        assert {k.name for k in system.iterdir()}==set(inventory) and all(sha(system/n)==v['sha256'] for n,v in inventory.items())
        assert subprocess.run(['mountpoint','-q',system]).returncode==0 and not subprocess.check_output(['ip','route','show','default']).strip()
        assert os.readlink('/proc/self/ns/net')!=p['host_netns'] and os.readlink('/proc/self/ns/mnt')!=p['host_mntns']
        registry=out/'registry.bin';shutil.copyfile(software/'registry.bin',registry)
        os.environ.update(GST_PLUGIN_PATH_1_0=str(software/'plugins'),GST_PLUGIN_SYSTEM_PATH_1_0='',
            GST_REGISTRY_1_0=str(registry),GST_REGISTRY_UPDATE='no',Q4T_SERVICE_ID=str(uuid.uuid4()),
            Q4T_POLICY_PARENT_PID=str(os.getpid()),Q4T_POLICY_PARENT_START=str(journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
        Stage(p).run()
