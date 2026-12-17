"""Feed the native HTTP errors into SDK transports with all retries disabled."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

here=Path(__file__).resolve().parent
w=here.parents[2]/'build'/here.name
sys.path.insert(0,str(here))
from planner_cases import prior,extra
load=lambda p:json.loads(p.read_bytes())
sdks=load(Path(sys.argv[1]))
inputs=dict(extra())
inputs.update({k:r for k,(r,_) in prior().items()})
data=load(w/'trial.json')
failed={key:row['native'] for key,row in data.items() if not row['native']['accepted']}
assert len(failed)==26
assert sha256((w/'wire').read_bytes()).hexdigest()==load(w/'wire-build.json')['wire']
raw=subprocess.check_output([w/'wire'],input=''.join(json.dumps(r)+'\n' for r in failed.values()),
                             text=True,timeout=12)
wire={k:json.loads(line) for k,line in zip(failed,raw.splitlines(),strict=True)}
(w/'wire.json').open('x').write(json.dumps(wire))
cases={}
for name,message in wire.items():
    head,body=message.split('\r\n\r\n')
    status=int(head.split()[1])
    native=failed[name]
    error=json.loads(body)
    assert status==native['status'] and all(error['error'][key]==native[key] for key in ('message','param','code'))
    path='/v1/responses'+('/input_tokens' if name.startswith('count-') else '')
    cases[name]=dict(path=path,body=inputs[name]['body'],status=status,error=error)

def run(k):
    path=sdks['sdks'][k]
    cmd=[sdks['node'],here/'request.mjs',path] if k.startswith('node') else [path,'-IB',here/'request.py']
    proc=subprocess.run(cmd,input=json.dumps(cases),capture_output=True,text=True,timeout=60)
    if proc.returncode:
        print(k,proc.stderr[-500:],flush=True)
        return k,{}
    return k,json.loads(proc.stdout)

with ThreadPoolExecutor(4) as pool:results=dict(pool.map(run,sdks['sdks']))
(w/'sdk.json').open('x').write(json.dumps(results))
for version,record in results.items():
    assert record['version']==version and record['cases'].keys()==cases.keys()
    for k,row in record['cases'].items():
        expected=dict(body=cases[k]['body'],**{t:failed[k][t] for t in ('status','code','param')})
        assert row==expected,(version,k,row)
print(len(wire),len(results),len(wire)*len(results),'POSTs on offline transports')
