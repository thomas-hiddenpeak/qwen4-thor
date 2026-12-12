"""Resume the first process's real response and cancel a new Python worker in flight."""
import argparse
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import shutil
import ssl
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from device import driver, events

def run(previous,port,ca,keys,sdks,out):
    prior=json.loads((previous/'execution.json').read_bytes())['business']
    ctx=ssl.create_default_context(cafile=ca)
    receipts=[]
    def call(label,method,path,body=None):
        client=HTTPSConnection('127.0.0.1',port,context=ctx,timeout=40)
        try:
            client.request(method,'/v1'+path,None if body is None else json.dumps(body),
                           {'Authorization':'Bearer '+keys['alpha'],'Content-Type':'application/json'})
            response=client.getresponse();raw=response.read(8<<20)
            assert len(raw)<8<<20 and all(v.encode() not in raw for v in keys.values())
            assert b'"domain_secrets"' not in raw
            (out/(label+'.wire.gz')).write_bytes(gzip.compress(raw,mtime=0))
            receipts.append(dict(name=label,status=response.status,sha256=hashlib.sha256(raw).hexdigest()))
            assert response.status==200,(label,response.status)
            return raw
        finally:client.close()
    route='/responses/'+prior['response']
    stored=call('stored','GET',route+'?include[]=code_interpreter_call.outputs')
    assert stored==gzip.decompress((previous/'stored.wire.gz').read_bytes())
    assert events(call('replay','GET',route+'?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false'))==events(gzip.decompress((previous/'initial.wire.gz').read_bytes()))
    objects=out/'objects'
    def claims():return set(objects.glob('*.tool_run.program_python_*.json'))
    initial=claims(); assert initial
    transient='cancel-probe.txt'
    python=f"with open('/mnt/data/{transient}','w') as f: f.write('uncommitted')\nprint(sum(i % 97 for i in range(8000000)))"
    js='const r=await tools.code_interpreter({code:'+json.dumps(python)+'}); text(r.logs);'
    pending=json.loads(call('background','POST','/responses',dict(model='qwen3.8-flash-next',
        tools=[dict(type='programmatic_tool_calling'),dict(type='code_interpreter',allowed_callers=['programmatic'],container=prior['container'])],
        input='Use one program invocation with the following exact JavaScript, then report its result.\n'+js,
        tool_choice={'type':'programmatic_tool_calling'},temperature=0,reasoning={'effort':'none'},background=True,
        max_tool_calls=2,max_output_tokens=650,store=True)))
    end=time.monotonic()+100
    engine=Path(sys.argv[sys.argv.index('--engine')+1]).resolve()
    pid=None
    while time.monotonic()<end:
        running=[p for p in claims()-initial if json.loads(p.read_bytes())['record']['data']['state']=='running']
        if running:
            for proc in Path('/proc').glob('[0-9]*'):
                try:
                    args=(proc/'cmdline').read_bytes().split(b'\0')
                    if b'--hosted-python-worker' in args and (proc/'exe').resolve(strict=True)==engine:
                        pid=int(proc.name);break
                except (FileNotFoundError,PermissionError,ProcessLookupError):pass
            if pid:break
        time.sleep(.012)
    else:raise TimeoutError('A new owned Python worker did not enter the running claim')
    claim,=running
    cancel=json.loads(call('cancel','POST','/responses/'+pending['id']+'/cancel'))
    assert cancel['status']=='cancelled'
    for _ in range(300):
        state=json.loads(claim.read_bytes())['record']['data']['state']
        if state=='interrupted' and not Path('/proc',str(pid)).exists():break
        time.sleep(.02)
    else:raise AssertionError('cancelled worker or active receipt still present')
    final=json.loads(call('cancelled','GET','/responses/'+pending['id']))
    assert final['status']=='cancelled'
    files=json.loads(call('files','GET','/containers/'+prior['container']+'/files'))['data']
    paths={x['path'] for x in files}
    assert '/mnt/data/'+transient not in paths and '/mnt/data/count' in paths and '/mnt/data/release.txt' in paths
    return dict(requests=receipts,worker_pid=pid,worker_reaped=True,receipt_state=state,pending=pending['id'],
                previous_response=prior['response'],restored_frames=prior['frames'],generated_responses=1,
                uncommitted_file_absent=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(add_help=False);parser.add_argument('--prior',required=True,type=Path)
    arg,rest=parser.parse_known_args();sys.argv[1:]=rest
    original=arg.prior.resolve(strict=True)
    report=json.loads((original/'execution.json').read_bytes())
    assert report['status']=='PASSED' and report['ports_free'] and report['before']==report['after']
    engine=Path(rest[rest.index('--engine')+1]);assert driver.sha(engine)==report['engine']
    before=driver.package.command
    def restore(core,manifest,*,state_directory):
        shutil.copytree(original/'objects',state_directory.parent/'objects')
        return before(core,manifest,state_directory=state_directory)
    driver.package.command=restore
    driver.run=lambda *x:run(original,*x)
    driver.main()
