"""Compare beta mode and conversation append with the baseline create observations."""
from pathlib import Path
from hashlib import sha256
import gzip,json,sys,subprocess,tempfile
here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
sys.path[:0]=[str(here),str(root)]
from cases import identity,cases
from edges import rows,storage

def invoke(exe, inputs):
    with tempfile.TemporaryDirectory(dir=w) as tmp:
        proc=subprocess.run([exe,Path(tmp)/'objects'],input=''.join(json.dumps(r)+'\n' for r in inputs.values()),
                            text=True,capture_output=True,check=True,timeout=90)
    return {k:dict(request=identity(r['body']),**json.loads(s))
            for (k,r),s in zip(inputs.items(),proc.stdout.splitlines(),strict=True)}

assert sha256((w/'probe').read_bytes()).hexdigest()==json.loads((w/'link.json').read_bytes())['probe_sha256']
observed={}
for scope,items in [('discovery',dict(cases())),('edge',dict(rows()))]:
    tasks={route+'/'+k:dict(body=row,beta=True,count=route=='input_tokens')
           for route in ('responses','input_tokens') for k,row in items.items()}
    observed[scope]=invoke(w/'probe',tasks)
prior=here.parent/'serve-conversation-output-contracts-20261217'
exe=w.parent/prior.name/'after'
assert sha256(exe.read_bytes()).hexdigest()==json.load(gzip.open(prior/'unit.json.gz'))['after-build']['after']
observed['append']={}
with tempfile.TemporaryDirectory(dir=w) as tmp:
    with subprocess.Popen([exe,Path(tmp)/'objects'],stdin=-1,stdout=-1,text=True) as proc:
        def post(path,body):
            print(json.dumps(dict(op='POST',path=path,body=body)),file=proc.stdin,flush=True)
            return json.loads(proc.stdout.readline())
        for name,body in storage():
            path='/v1/conversations'
            ident=post(path,{})['value']['id']
            reply=post(path+'/'+ident+'/items',body)
            observed['append']['conversation/'+name]=dict(request=identity(body),status=reply['status'],
                accepted=reply['status']==200,code=reply['code'],message=reply['message'],
                param=reply['value'].get('param',''))
        proc.stdin.close()
        assert proc.wait(timeout=8)==0
(w/'alternate.json').open('x').write(json.dumps(observed))
for key,table in observed.items():
    prior=json.loads((w/('native.json' if key=='discovery' else 'edges-native.json')).read_bytes())
    delta=[k for k,v in table.items() if v!=prior[k]]
    print(key,len(table),len(delta),delta[:5])
