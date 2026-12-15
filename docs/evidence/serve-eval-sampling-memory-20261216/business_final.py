"""Scoped Evals admission and Chat continuity. One ephemeral process, no restart."""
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
     '--client-policy-file',str(policy),'--object-store-dir',str(out/'objects'),'--background-max-input-mib','1']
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
    title='q4t eval admission'
    model_id='qwen3.8-flash-next'
    report.update(phase='cases',start_jobs=json.loads(config)['responses_background'],
                  start_errors=json.loads(config)['evaluation_run_errors'])
    def observe(label):
        code,wire=api('GET','/v1/config')
        v=json.loads(wire)
        assert code==200 and v['protocol_source_sha256']==native['protocol'] and proc.poll() is None
        j=v['responses_background']
        report.setdefault('observations',[]).append(dict(label=label,**j,eval_errors=v['evaluation_run_errors']))
        return j
    def req(method,url,name,body=None,client='alpha',expected=(200,201)):
        if body is not None:save(name+'-request.json',body)
        code,wire=api(method,url,client=client,body=body,name=name+'.wire')
        assert code in expected,(name,code,wire[:400])
        return json.loads(wire)
    def arrivals(label,url,attempts=42):
        for i in range(attempts):
            if i:time.sleep(.45)
            observe(label+'-'+str(i))
            r=req('GET',url,label+'-'+str(i))
            if r['status'] not in ('queued','in_progress'):return r
        raise AssertionError('Eval did not reach terminal')
    definition=dict(name=title,data_source_config=dict(type='custom',item_schema=dict(type='object',
                    properties={'count':{'type':'integer'}},required=['count']),include_sample_schema=True),
                    testing_criteria=[dict(name='Count check',type='string_check',input='{{sample.output_text}}',
                    operation='eq',reference='{{item.count}}')])
    evaluated=req('POST','/v1/evals','definition',definition)
    base='/v1/evals/'+evaluated['id']+'/runs'
    def make_run(n):
        template=[dict(role='user',content='Reply with only the number {{item.count}}. No other words.')]
        data=dict(type='completions',model=model_id,input_messages=dict(type='template',template=template),
                  sampling_params=dict(temperature=0,reasoning_effort='none',max_completion_tokens=48),
                  source=dict(type='file_content',content=[{'item':dict(count=157,note='x'*n)}]))
        return dict(data_source=data)
    failures=[]
    for label,n in [('oversize',600*1024),('normal',96*1024)]:
        run=req('POST',base,label+'-create',make_run(n))
        path=base+'/'+run['id']
        result=arrivals(label,path)
        assert run['id']==result['id'] and result['eval_id']==evaluated['id']
        req('GET',path,label+'-foreign',client='beta',expected=(404,))
        outputs=req('GET',path+'/output_items',label+'-items')['data']
        summary=dict(status=result['status'],error=result.get('error'),results=result['result_counts'],
                     model_usage=result.get('per_model_usage'),outputs=len(outputs))
        report[label]=summary
        if label=='oversize':
            if not (summary['status']=='failed' and (summary['error'] or {}).get('code')=='eval_sample_too_large'
                    and not outputs and not summary['model_usage']):failures.append('oversize')
            chat=dict(model=model_id,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                      temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
            live=req('POST','/v1/chat/completions','beta-chat',body=chat,client='beta')
            choice=live['choices'][0]
            report['chat']={'text':choice['message']['content'],'finish':choice['finish_reason']}
            if not (choice['finish_reason']=='stop' and report['chat']['text'].strip()=='42'):failures.append('online')
        else:
            if not (summary['status']=='completed' and summary['results']['passed']==1 and len(outputs)==1
                   and summary['model_usage'][0]['invocation_count']==1
                   and outputs[0]['status']=='pass' and outputs[0]['results'][0]['passed'] is True
                   and outputs[0]['sample']['finish_reason']=='stop'
                   and outputs[0]['sample']['output']==[{'role':'assistant','content':'157'}]):failures.append('normal')
        print(label,summary,flush=True)
    jobs=observe('finished')
    assert all(jobs[key]==0 for key in ['owned','running','queued','uncertain','input_bytes','input_reserved_bytes'])
    assert report['start_errors']==report['observations'][-1]['eval_errors']
    assert api('GET','/readyz')[0]==200 and proc.poll() is None
    assert sha(Path('/proc',str(proc.pid),'exe'))==native['engine']
    report.update(phase='captured',ready_after=True,failures=failures)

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
assert not report['failures'] and len(report['requests'])<=94
assert not Path('/proc',str(proc.pid)).exists()
for endpoint in [port,ops]:
    with socket.socket() as check:
        assert check.connect_ex(('127.0.0.1',endpoint))!=0
print('closed',report['starts'],report['chat'],len(report['requests']))
