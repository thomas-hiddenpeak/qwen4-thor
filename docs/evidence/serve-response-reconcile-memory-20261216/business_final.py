"""Scoped background reconciliation and Chat continuity. One ephemeral process, no restart."""
import hashlib,http.client as http,json,os,secrets,signal,socket,subprocess,sys,time
from contextlib import closing
from pathlib import Path
w=Path(__file__).resolve().parent
host=Path(sys.argv[1]).resolve()
out=Path(sys.argv[2]).resolve()
os.umask(0o077)
out.mkdir(mode=0o700,parents=True,exist_ok=False)
root=w.parents[1]
assert out.is_relative_to(root/'.q4t-work') and '/lease/' not in str(out)
load=lambda p: json.loads(p.read_bytes())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
save=lambda name,data:(out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
native=load(w/'native.json')
pkg=load(root/'docs/evidence/serve-responses-group-20261215/registration/packages.json')['primary']
installed=(host/'build/service').resolve(strict=True)
core=installed/'engine'
def registered():
    state=host/'build/service-native-state'
    ledger=load(state/'ledger.json')['state']
    assert ledger['desired']=='STOPPED' and not any(ledger['active'].values())
    assert sha(host/'build/service/manifest.json')==pkg['manifest_sha256']
    assert sha(host/'build/q4t')==pkg['binary']==sha(core/'q4t')
    return {str(p.relative_to(state)):sha(p) for p in state.rglob('*') if p.is_file() and
            (p==state/'ledger.json' or p.relative_to(state).parts[0].startswith(('client-','outer-recovery')))}
before=registered()
assert len(before)==13 and sha(w/'q4t')==native['engine']
assert os.statvfs(w).f_bavail*os.statvfs(w).f_frsize>12*2**30
model=load(core/'manifest.json')['model_dir']
assert Path(model).is_dir() and model.endswith('Qwen3.8-Flash-Next-NVFP4-SSD-Stream')
with socket.socket() as a,socket.socket() as b:
    a.bind(('127.0.0.1',0));b.bind(('127.0.0.1',0))
    port,ops=a.getsockname()[1],b.getsockname()[1]
token=secrets.token_hex(32)
policy=out/'policy.json'
clients=[dict(id=name,max_inflight=2,max_control_inflight=4,max_prompt_tokens=4096,max_output_tokens=3457,
              max_body_bytes=1048576,requests_per_minute=40,tokens_per_minute=60000) for name in ('alpha','beta')]
save(policy.name,dict(version=2,gateway_token=token,clients=clients,fair_queue=True))
cmd=[str(w/'q4t'),'serve','--host','127.0.0.1','--port',str(port),'--operations-port',str(ops),
     '--model-dir',model,'--max-seq','1','--max-prefill','2048','--max-len','8192','--max-tokens','256',
     '--max-inflight-requests','8','--max-queued-requests','3','--min-available-memory-mib','2048',
     '--memory-recovery-margin-mib','512','--startup-memory-headroom-mib','2048','--mtp','--mtp-k','3',
     '--client-policy-file',str(policy),'--object-store-dir',str(out/'objects'),'--background-max-input-mib','1','--object-io-timeout-ms','3000']
start=time.monotonic()
report=dict(phase='startup',starts=0,registered=pkg['manifest_sha256'],engine=native['engine'],protocol=native['protocol'],
            flags=cmd[1:],requests=[],protected_before=len(before))
def api(method,path,*,client='alpha',body=None,name=None):
    admin=name is None
    headers={'Connection':'close'}
    if not admin:
        headers.update({'Content-Type':'application/json',
                        'X-Q4T-Client-Id':client,'X-Q4T-Gateway-Token':token})
    with closing(http.HTTPConnection('127.0.0.1',ops if admin else port,timeout=3 if admin else 110)) as conn:
        conn.request(method,path,None if body is None else json.dumps(body).encode(),headers)
        r=conn.getresponse()
        data=r.read(8*2**20)
        assert len(data)<8*2**20
        if not admin:
            assert token.encode() not in data
            (out/name).write_bytes(data)
            report['requests'].append(dict(name=name,status=r.status,bytes=len(data),sha256=sha(out/name)))
            print(method,name,r.status,len(data),flush=True)
        return r.status,data
def stop(_sig,_frame):raise TimeoutError('Scoped acceptance stopped')
signal.signal(signal.SIGALRM,stop)
signal.signal(signal.SIGTERM,stop)
signal.alarm(360)
proc=None
try:
    with (out/'model.log').open('xb') as log:
        proc=subprocess.Popen(cmd,cwd=out,stdin=subprocess.DEVNULL,stdout=log,stderr=log)
    report.update(starts=1,pid=proc.pid)
    while time.monotonic()-start<210:
        assert proc.poll() is None,'Child exited while starting'
        try:
            if api('GET','/readyz')[0]==200:break
        except OSError:pass
        time.sleep(.4)
    else:raise TimeoutError('readiness')
    assert sha(Path('/proc',str(proc.pid),'exe'))==native['engine']
    status,config=api('GET','/v1/config')
    assert status==200 and json.loads(config)['protocol_source_sha256']==native['protocol']
    report.update(phase='requests',ready=round(time.monotonic()-start,2),observations=[])
    import re
    def seen(label, detailed=False):
        status,cfg=api('GET','/v1/config')
        assert status==200 and proc.poll() is None
        cfg=json.loads(cfg)
        assert cfg['protocol_source_sha256']==native['protocol']
        row=dict(label=label,t=round(time.monotonic()-start,4),jobs=cfg['responses_background'],
                 storage=cfg['application_state_health'])
        report['observations'].append(row)
        if detailed:
            row['ready']=api('GET','/readyz')[0]
            status,metrics=api('GET','/metrics')
            assert status==200 and row['ready']==200
            for key in ('optional_memory_reserved_bytes','request_body_bytes'):
                found=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',metrics,re.M)
                assert found,key
                row[key]=int(float(found[1]))
        return row
    def ask(label,path,client='alpha',body=None,expected=200):
        assert len(report['requests'])<16
        if body is not None:save(label+'-request.json',body)
        code,text=api('GET' if body is None else 'POST',path,client=client,body=body,name=label+'.wire')
        report['requests'][-1].update(client=client,path=path,method='GET' if body is None else 'POST')
        assert code==expected,(code,label,text[:195])
        return json.loads(text)
    def private_store(pid):
        base=Path('/proc',str(pid))
        if os.stat(base).st_uid!=os.getuid():return False
        if not (base/'exe').samefile(w/'q4t'):return False
        if int((base/'stat').read_text().rsplit(')',1)[1].split()[1])!=proc.pid:return False
        args=(base/'cmdline').read_bytes().split(b'\0')
        if args[1:3]!=[b'--q4t-object-worker',str(proc.pid).encode()]:return False
        for fd in (base/'fd').iterdir():
            try:ref=os.readlink(fd)
            except FileNotFoundError:continue
            if ref==str(out/'objects'):return True
        return False
    def direct_children(parent):
        kids=set()
        for i,path in enumerate(Path('/proc').iterdir()):
            assert i<65536
            if not path.name.isdigit():continue
            try:stat=(path/'stat').read_bytes()
            except OSError:continue
            fields=stat.rsplit(b')',1)[-1].split()
            if len(fields)>1 and fields[1]==str(parent).encode():
                kids.add(int(path.name))
        return kids
    def worker():
        kids=direct_children(proc.pid)
        owned=[]
        for pid in kids:
            try:
                if private_store(pid):owned.append(pid)
            except FileNotFoundError:pass
        assert len(owned)==1,len(owned)
        return owned[0]
    model='qwen3.8-flash-next'
    base='/v1/responses/'
    ask('missing',base+'resp_'+'0'*32,expected=404)
    pid=worker()
    report.update(object_pid=pid,phase='storage')
    before_job=seen('baseline',True)
    assert not before_job['jobs']['owned']
    def unassigned(row):
        storage=row['storage']
        active=storage['workers_started']-storage['workers_reaped']
        assert active in (0,1)
        # GrammarControl defaults for the application state worker, returned at reap.
        return row['optional_memory_reserved_bytes']-active*2**31-row['jobs']['input_reserved_bytes']
    assert unassigned(before_job)>=0
    long=dict(model=model,background=True,store=True,temperature=0,reasoning=dict(effort='none'),
              input='Write the integers from 1 to 100 in ascending order, one per line. No other text.',
              max_output_tokens=160)
    short=dict(long,input='What is 120 plus 37? Reply with only the number.',max_output_tokens=36)
    alpha=ask('alpha',base[:-1],body=long)
    assert alpha['status']=='queued'
    path=base+alpha['id']
    for i in range(4):
        status=ask('started-'+str(i),path)
        assert status['id']==alpha['id']
        if status['status']=='in_progress':break
        time.sleep(.02)
    assert status['status']=='in_progress'
    handle=os.pidfd_open(pid)
    try:
        assert private_store(pid) and proc.poll() is None
        signal.pidfd_send_signal(handle,signal.SIGSTOP)
        armed=time.monotonic()
        report['pause']=dict(checked_parent=proc.pid,pid=pid,verified_exe=True,verified_private_directory=True)
        running=seen('running',True)
        assert running['jobs']['running']==1 and running['jobs']['input_reserved_bytes']>=running['jobs']['input_bytes']>0
        print('running',running['jobs']['input_bytes'],running['jobs']['input_reserved_bytes'],flush=True)
        drained=None
        for i in range(150):
            time.sleep(.040)
            snap=seen('poll')
            if snap['jobs']['uncertain']:
                snap['label']='uncertain'
                drained=snap
                break
            if time.monotonic()-armed>7:break
        assert drained is not None,'Unconfirmed storage outcome was not observed'
        j=drained['jobs']
        assert j['owned']==1 and not any(j[k] for k in ('input_bytes','input_reserved_bytes','running','queued'))
        check=seen('post-drain',True)
        print('uncertain',drained['jobs'],flush=True)
        assert not check['jobs']['input_reserved_bytes']
        report['accounting']={r['label']:unassigned(r) for r in (before_job,running,check)}
    finally:
        try:signal.pidfd_send_signal(handle,signal.SIGCONT)
        except ProcessLookupError:pass
        finally:os.close(handle)
        if report.get('pause'):report['pause']['elapsed']=round(time.monotonic()-armed,3)
    report['phase']='continuity'
    chat=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
              temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    answer=ask('beta-chat','/v1/chat/completions','beta',chat)['choices'][0]
    report['chat']=dict(text=answer['message']['content'],finish=answer['finish_reason'])
    assert report['chat']['text'].strip()=='42' and report['chat']['finish']=='stop'
    def idle(label):
        for i in range(50):
            row=seen(label)
            if not row['jobs']['owned']:return row
            time.sleep(.18)
        raise AssertionError(label+' did not drain')
    idle('reconciling')
    final=ask('interrupted',path)
    assert final['id']==alpha['id'] and final['status']=='failed'
    assert final['error']['code']=='background_execution_interrupted',final.get('error')
    assert 'error' in ask('beta-foreign',path,'beta',expected=404)
    report['original']=dict(status=final['status'],error=final['error']['code'])
    other=ask('beta',base[:-1],'beta',short)
    assert other['status']=='queued' and other['id']!=alpha['id']
    idle('following')
    success=ask('completed',base+other['id'],'beta')
    assert success['id']==other['id'] and success['status']=='completed'
    texts=[c['text'] for msg in success['output'] if msg['type']=='message'
           for c in msg['content'] if c['type']=='output_text']
    assert len(texts)==1 and texts[0].strip()=='157',texts
    report['second']=dict(status=success['status'],answer=texts[0])
    assert 'error' in ask('alpha-foreign',base+other['id'],expected=404)
    assert ask('stable',path)==final
    end=seen('final',True)
    assert end['storage']['workers_reaped']>before_job['storage']['workers_reaped']
    assert end['storage']['workers_started']>before_job['storage']['workers_started']
    assert not Path('/proc',str(pid)).exists() and worker()!=pid
    assert not any(end['jobs'][k] for k in ['owned','running','queued','uncertain','input_bytes','input_reserved_bytes'])
    assert end['optional_memory_reserved_bytes']==before_job['optional_memory_reserved_bytes']
    assert not end['request_body_bytes']
    assert sha(Path('/proc',str(proc.pid),'exe'))==native['engine'] and proc.poll() is None
    report['accounting']['final']=unassigned(end)
    lines=(out/'model.log').read_text().splitlines()
    request=[line for line in lines if alpha['id'] in line and 'event=end' in line]
    assert len(request)==1
    report['diagnostic']=request[0]
    report.update(phase='captured',ready_after=True,failures=[])
    if 'reason=object_commit_unknown' not in request[0] or 'response_parse_failed' in request[0]:
        report['failures'].append('storage error classification')
    if len(set(report['accounting'].values()))!=1:
        report['failures'].append('unexplained reservation change')

finally:
    signal.alarm(0)
    if proc is not None:
        if proc.poll() is None:
            proc.terminate()
            try:proc.wait(38)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(8);report['forced']=True
        report['exit']=proc.returncode
    policy.unlink(missing_ok=True)
    report['registered_unchanged']=before==registered()
    report['elapsed']=round(time.monotonic()-start,2)
    save('capture.json',report)
    print('stopped',report['elapsed'],report.get('exit'),report['registered_unchanged'],flush=True)
assert report['phase']=='captured' and report['registered_unchanged'] and report['exit']==0
assert not report['failures'] and len(report['requests'])<=16
assert not Path('/proc',str(proc.pid)).exists()
for endpoint in [port,ops]:
    with socket.socket() as check:
        assert check.connect_ex(('127.0.0.1',endpoint))!=0
print('closed',report['starts'],report['chat'],len(report['requests']))
