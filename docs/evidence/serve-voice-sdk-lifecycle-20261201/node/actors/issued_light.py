"""Run both actual Node SDKs against rev644's registered light capacity, with passive host observations."""
from datetime import datetime,timezone
import copy,json,os,re,subprocess,sys,threading,time,uuid
from pathlib import Path
import stage
from tools.serve_recovery import profile_record
from tools.evalscope.nvml_process_query import verify_lease_samples
from capture_business import verify_bytes
read,save,sha,require=stage.read,stage.save,stage.sha,stage.require
here=Path(__file__).resolve().parent
repo=stage.repo
out=repo/'.q4t-work/issued-node-voice-light-01'
lease=out/'lease'
def selected(plan):
    pub,service,outer,inner,pins=stage.registered()
    profile=service/'profile-light.json'
    recorded=read(stage.evidence/'profiles.json')['roles']['light']['record_sha256']
    require(sha(profile)==recorded==outer['files']['profile-light.json'],'Unverified light record')
    light=profile_record.read(profile)['capacity']
    cap=outer['recovery_profiles']['profiles']
    require(cap['light']==light==read(stage.evidence/'capacities.json')['roles']['light']['capacity'] and
            cap['primary']==dict(light,mtp_enabled=True) and light['mtp_enabled'] is False and light['allow_media'] is True,'Capacity mismatch')
    primary=stage.command(service,inner,out,(plan['port'],plan['operations_port']))
    inner=copy.deepcopy(inner)
    inner['settings']['profile']={k:light[k] for k in inner['settings']['profile']}
    args=stage.command(service,inner,out,(plan['port'],plan['operations_port']))
    require(len(args)==len(primary) and [(a,b) for a,b in zip(primary,args) if a!=b]==[('--mtp','--no-mtp')],'CLI mismatch')
    require(args[0]==plan['binary'] and sha(Path(args[0]))==pub['engine']==pins['engine']==plan['binary_sha256'] and plan['publication']==pub['publication_revision']==644 and
            plan['manifest']==pub['primary']==pins['manifest'] and sha(Path(plan['ingress']))==pins['entry'],'Issued identity mismatch')
    return args,recorded
def authors():
    return {str(k):sha(k) for k in (Path(__file__),here/'namespace.sh',here/'stage.py',here/'capture_exchange.py',here/'capture_business.py',stage.voice_cpu,repo/'docs/evidence/serve-voice-sdk-lifecycle-20261201/candidate-light-accept.json')}
def verify(plan):
    args,profile=selected(plan)
    require(plan['packaged_command']==args and plan['profile_sha256']==profile and plan['sources_checked']==authors() and
            all(sha(k)==d for k,d in plan['sources'].items()) and all(sha(k)==d for k,d in plan['protected'].items()) and all(stage.file_identity(k)==d for k,d in plan['auxiliary_stat'].items()) and
            plan['cpu_sha256']==sha(stage.voice_cpu) and plan['limits']==stage.limits and (stage.limits['starts'],stage.limits['sdk_requests'],stage.limits['chats'])==(1,26,1) and
            plan['clients']==list(stage.business.CLIENTS[4:]) and len(plan['sdk_files'])>=4000 and len(plan['protected'])==20,'Source, policy or asset mismatch')
def mem(path,names):
    data={}
    for line in path.read_text().splitlines():
        k,_,v=line.partition(':')
        if k in names:data[k]=int(v.split()[0])*1024
    return data
def observe(server,stop):
    # Files from procfs only. Failure of this optional observer cannot stop q4t.
    try:
        with (out/'host-pressure.jsonl').open('x') as f:
            for _ in range(stage.limits['seconds']+5):
                try:
                    vm={k:int(v) for k,v in (l.split() for l in Path('/proc/vmstat').read_text().splitlines()) if k.startswith(('compact_','allocstall','pgscan_direct','oom_kill'))}
                    row=dict(utc=datetime.now(timezone.utc).isoformat(),monotonic=time.monotonic(),budget=server.counts.copy(),host=mem(Path('/proc/meminfo'),{'MemFree','MemAvailable','Cached','AnonPages','Shmem','SUnreclaim','Unevictable','CmaFree','CmaTotal','SwapFree','Dirty'}),vm=vm,buddy=Path('/proc/buddyinfo').read_text().splitlines(),pressure=Path('/proc/pressure/memory').read_text().splitlines())
                    if server.model is not None:
                        try:row['model']=mem(Path('/proc')/str(server.model.pid)/'status',{'VmRSS','VmLck','RssAnon','RssFile','VmPin'})
                        except FileNotFoundError:pass
                    f.write(json.dumps(row,separators=(',',':'))+'\n');f.flush()
                except (OSError,ValueError):pass
                if stop.wait(1):break
    except OSError:pass
def run():
    plan=read(out/'light.json')
    verify(plan)
    links=json.loads(subprocess.check_output(['ip','-j','addr']))
    require(os.readlink('/proc/self/ns/net')!=plan['host_netns'] and [x['ifname'] for x in links]==['lo'] and
            not subprocess.check_output(['ip','route','show','default']).strip(),'Private loopback required')
    os.environ.update(Q4T_SERVICE_ID=str(uuid.uuid4()),Q4T_POLICY_PARENT_PID=str(os.getpid()),Q4T_POLICY_PARENT_START=str(stage.journal.process_start(os.getpid())),Q4T_MODEL_GENERATION='1')
    with stage.base.lifecycle.child_subreaper():
        driver=stage.Stage(plan);stop=threading.Event()
        t=threading.Thread(target=observe,args=(driver,stop),daemon=True);t.start()
        try:driver.run()
        finally:stop.set();t.join(3)
def check():
    p=read(out/'light.json');verify(p)
    l=read(lease/'exit.json')
    observe=[json.loads(x) for x in (lease/'nvml-queries.jsonl').read_text().splitlines()]
    verify_lease_samples(l,observe)
    require({pid for i in observe for pid in i['pids']}=={read(out/'model-identity.json')['pid']} and l['status']=='COMPLETED' and l['nvml_session']['worker_reaped'],'Incomplete strict GPU custody')
    cl=read(out/'cleanup.json');result=read(out/'result.json');biz=read(out/'business.json')
    require(result['status']==biz['status']=='PASS' and result['default_unchanged'] and not cl['remaining'] and cl['ports_released'] and cl['model_exit']==0 and cl['lease_continuously_held'] and
            result['counts']['sdk_requests']==biz['sdk_requests']==26 and result['counts']['chats']==result['counts']['starts']==result['counts']['ingress_starts']==1 and
            result['seconds']<=stage.limits['seconds'] and read(out/'after-voices.wire')['choices'][0]['message']['content'].strip()=='42','Runtime result or cleanup mismatch')
    rows=read(out/'wire.json');verify_bytes(out,rows)
    clips={k:stage.capture.describe(Path(v['path'])) for k,v in p['clips'].items()}
    require(len(rows)==len({r['trace'] for r in rows})==26 and sha(out/'wire.json')==biz['wire_sha256'],'Duplicate or incomplete wire')
    it=iter(rows)
    for i,summary in zip((4,5),biz['clients'],strict=True):
        sdk=stage.business.CLIENTS[i];role,peer=(('alpha','beta') if i%2==0 else ('beta','alpha'))
        def take(label,action,owner,fields,clip,status):
            row=next(it)
            require(row['label']==label and row['sdk']==sdk,'Replayed JS receipt order mismatch')
            return row
        require(stage.business.scenario(sdk,i,role,peer,clips,take)==summary,'Independent JS replay failed')
    require(next(it,None) is None,'Extra JS requests')
    save(out/'accepted.json',dict(status='PASS',publication=p['publication'],package_manifest=p['manifest'],issued_engine=p['binary_sha256'],native_ingress=p['ingress_sha256'],light_profile_record=p['profile_sha256'],published_sources=stage.git(repo,'rev-parse','HEAD'),counts=result['counts'],clients=biz['clients'],chat='42',wire_sha256=sha(out/'wire.json'),lease_status=l['status'],lease_sha256=sha(lease/'exit.json'),nvml_queries=len(observe),private_sha256={x:sha(out/x) for x in ('light.json','plan.json','result.json','cleanup.json','business.json','after-voices.wire','host-pressure.jsonl')},seconds=result['seconds'],ports_released=True,sampler_reaped=True,protected_files=20))
if __name__=='__main__':
    if sys.argv[1]=='prepare':
        plan=stage.prepare(out);cmd,profile=selected(plan)
        derived=dict(plan,packaged_command=cmd,clients=list(stage.business.CLIENTS[4:]),profile_sha256=profile,sources_checked=authors())
        verify(derived);save(out/'light.json',derived)
    elif sys.argv[1]=='run':run()
    elif sys.argv[1]=='check':check()
    else:raise SystemExit(2)
