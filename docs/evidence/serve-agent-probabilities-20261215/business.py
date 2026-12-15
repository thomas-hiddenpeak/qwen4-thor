"""One isolated model launch, three deterministic delegated Responses, no replay of POSTs."""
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
pkg=load(root/'docs/evidence/serve-guardian-readers-20261215/registration/packages.json')['primary']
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
     '--client-policy-file',str(policy),'--object-store-dir',str(out/'objects')]
start=time.monotonic()
report=dict(phase='startup',starts=0,registered=pkg['manifest_sha256'],engine=native['engine'],protocol=native['protocol'],
            flags=cmd[1:],requests=[],protected_before=len(before))
def api(method,path,*,client='alpha',body=None,name=None):
    admin=name is None
    headers={'Connection':'close'}
    if not admin:
        headers.update({'Content-Type':'application/json','OpenAI-Beta':'responses_multi_agent=v1',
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
signal.alarm(520)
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
    report.update(phase='requests',ready=round(time.monotonic()-start,2))
    prompt=('First use multi_agent_spawn_agent with name "reader" and task '
            '"Reply only with the decimal integer equal to 19 plus 18. Do not delegate." '
            'Then use multi_agent_wait_agent for root/reader. Finally reply only with '
            'the number reported by that worker.')
    for case,options in [('include',dict(include=['message.output_text.logprobs'],stream=True)),
                         ('top',dict(top_logprobs=2,stream=False)),('ordinary',dict(stream=True))]:
        body=dict(model='qwen3.8-flash-next',reasoning=dict(effort='none'),input=prompt,
                  max_output_tokens=384,temperature=0,store=True,
                  multi_agent=dict(enabled=True,max_concurrent_subagents=1),**options)
        save(case+'-request.json',body)
        status,raw=api('POST','/v1/responses?beta=true',body=body,name=case+'-create.wire')
        if status!=200:
            print('rejected',raw[:320],flush=True)
            continue
        if body['stream']:
            events=[json.loads(s[6:]) for s in raw.splitlines() if s.startswith(b'data: {')]
            if not events or 'response' not in events[-1]:
                print('bad finish',raw[-355:],flush=True);continue
            res=events[-1]['response']
        else:res=json.loads(raw)
        print(case,res.get('status'),res.get('error'),[i['type'] for i in res.get('output',[])],flush=True)
        rid=res['id']
        assert rid.startswith('resp_') and rid.replace('_','').isalnum()
        route='/v1/responses/'+rid
        inc='include%5B%5D=message.output_text.logprobs'
        for view,query in [('visible','?'+inc),('hidden',''),('stream','?stream=true&'+inc),('plain','?stream=true')]:
            api('GET',route+query,name=case+'-'+view+'.wire')
        api('GET',route+'?'+inc,client='beta',name=case+'-foreign.wire')
        assert proc.poll() is None and api('GET','/readyz')[0]==200
    report.update(phase='captured',ready_after=True)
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
assert len(report['requests'])==18 and all(r['status']==(404 if 'foreign' in r['name'] else 200) for r in report['requests'])
