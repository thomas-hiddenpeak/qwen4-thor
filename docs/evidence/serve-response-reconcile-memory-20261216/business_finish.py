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
prior=out.parents[1]/'final/http'
assert (prior/'objects').is_dir()
cmd=[str(w/'q4t'),'serve','--host','127.0.0.1','--port',str(port),'--operations-port',str(ops),
     '--model-dir',model,'--max-seq','1','--max-prefill','2048','--max-len','8192','--max-tokens','256',
     '--max-inflight-requests','8','--max-queued-requests','3','--min-available-memory-mib','2048',
     '--memory-recovery-margin-mib','512','--startup-memory-headroom-mib','2048','--mtp','--mtp-k','3',
     '--client-policy-file',str(policy),'--object-store-dir',str(prior/'objects'),'--background-max-input-mib','1','--object-io-timeout-ms','3000']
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
        assert len(report['requests'])<6
        if body is not None:save(label+'-request.json',body)
        code,text=api('GET' if body is None else 'POST',path,client=client,body=body,name=label+'.wire')
        report['requests'][-1].update(client=client,path=path,method='GET' if body is None else 'POST')
        assert code==expected,(code,label,text[:195])
        return json.loads(text)
    report['phase']='readback'
    previous=load(prior/'capture.json')
    assert previous['exit']==0 and previous['engine']==native['engine'] and not Path('/proc',str(previous['pid'])).exists()
    assert previous['chat']['text'].strip()=='42'
    assert len(set(previous['accounting'].values()))==1
    alpha=load(prior/'alpha.wire')
    expected=load(prior/'interrupted.wire')
    assert alpha['id']==expected['id'] and expected['status']=='failed'
    assert expected['error']['code']=='server_error' and expected['error']['type']=='background_execution_interrupted'
    lines=(prior/'model.log').read_text().splitlines()
    end,=[r for r in lines if alpha['id'] in r and 'event=end' in r]
    assert 'reason=object_commit_unknown' in end and 'response_parse_failed' not in end and 'released=1' in end
    report.update(previous_id=alpha['id'],previous_pid=previous['pid'],diagnostic=end)
    model='qwen3.8-flash-next'
    base='/v1/responses/'
    path=base+alpha['id']
    assert ask('original',path)==expected
    assert 'error' in ask('beta-foreign',path,'beta',expected=404)
    start_row=seen('baseline',True)
    assert not start_row['jobs']['owned']
    report['phase']='following'
    request=dict(model=model,background=True,store=True,temperature=0,reasoning=dict(effort='none'),
                 input='Reply with only the number 157. No other words.',max_output_tokens=48)
    new=ask('beta',base[:-1],'beta',request)
    assert new['status']=='queued' and new['id']!=alpha['id']
    for i in range(75):
        item=seen('following')
        if not item['jobs']['owned']:break
        time.sleep(.16)
    assert not item['jobs']['owned']
    success=ask('completed',base+new['id'],'beta')
    assert success['id']==new['id'] and success['status']=='completed'
    texts=[c['text'] for msg in success['output'] if msg['type']=='message'
           for c in msg['content'] if c['type']=='output_text']
    report['second']=dict(status=success['status'],answer=texts,usage=success['usage'])
    assert 'error' in ask('alpha-foreign',base+new['id'],expected=404)
    assert ask('stable',path)==expected
    final=seen('final',True)
    assert not any(final['jobs'][k] for k in ['owned','running','queued','uncertain','input_bytes','input_reserved_bytes','recovered'])
    assert not final['request_body_bytes'] and final['optional_memory_reserved_bytes']==start_row['optional_memory_reserved_bytes']
    assert sha(Path('/proc',str(proc.pid),'exe'))==native['engine'] and proc.poll() is None
    report.update(phase='captured',ready_after=True,failures=[])
    if len(texts)!=1 or texts[0].strip()!='157': report['failures'].append('answer')
    assert len(report['requests'])==6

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
assert not report['failures'] and len(report['requests'])==6
assert not Path('/proc',str(proc.pid)).exists()
for endpoint in [port,ops]:
    with socket.socket() as check:
        assert check.connect_ex(('127.0.0.1',endpoint))!=0
print('closed',report['starts'],report['second'],len(report['requests']))
