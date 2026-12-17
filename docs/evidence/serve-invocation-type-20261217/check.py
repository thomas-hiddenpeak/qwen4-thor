from pathlib import Path
import json,sys,subprocess,tempfile,gzip
from hashlib import sha256
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w))
from fixtures import fixtures,digest
root=w.parents[1]
phase=sys.argv[1]
if phase=='before':
    prior='serve-inline-discovery-20261217'
    expected=json.load(gzip.open(root/'docs/evidence'/prior/'observations.json.gz'))['link']['probe_sha256']
    exe=w.parent/prior/'probe'
else:
    expected=json.loads((w/'link.json').read_bytes())['probe_sha256']
    exe=w/'probe'
assert sha256(exe.read_bytes()).hexdigest()==expected
rows={route+'/'+k:dict(body=body,beta=False,count=route=='count') for k,body,_ in fixtures() for route in ('create','count')}
expected_ok={route+'/'+k:v for k,_,v in fixtures() for route in ('create','count')}
with tempfile.TemporaryDirectory(dir=w) as tmp:
    run=subprocess.run([exe,Path(tmp)/'objects'],text=True,timeout=60,check=True,capture_output=True,input=''.join(json.dumps(r)+'\n' for r in rows.values()))
observed={k:dict(body=digest(r['body']),**json.loads(line)) for (k,r),line in zip(rows.items(),run.stdout.splitlines(),strict=True)}
with (w/(phase+'.json')).open('x') as f:json.dump(observed,f)
print(phase,len(rows),sum(d['accepted']!=expected_ok[k] for k,d in observed.items()))
for k,d in observed.items():
    if d['accepted']!=expected_ok[k] and k.startswith('create/'):print(k,d['status'],d['code'],d['param'],d['message'][:42])
