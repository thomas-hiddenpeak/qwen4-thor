"""Feed the six original Chat/preflight bodies through a scoped CPU store."""
from pathlib import Path
import hashlib,json,subprocess,sys,tempfile
w=Path(__file__).resolve().parent
sys.path[:0]=[str(w),str(w.parents[1])]
from matrix import fixtures
from tools.serve_protocol.check_contract import load_validators,strict_json
routes=load_validators()
cases=json.loads((w/'before.json').read_bytes())
items={k:f for k,f in fixtures() if any((p is None)!=cases[k]['native']['accepted'] for p in cases[k]['paths'].values())}
assert len(items)==6
assert all(hashlib.sha256(f['raw'].encode()).hexdigest()==cases[k]['sha'] and
           routes[f['kind']].is_valid(strict_json(f['raw'])) for k,f in items.items())
assert hashlib.sha256((w/'audio').read_bytes()).hexdigest()==json.loads((w/'audio-build.json').read_bytes())['sha256']
folder=Path(tempfile.mkdtemp(dir=w,prefix='audio-store-'))
raw=''.join(f['raw']+'\n' for f in items.values())
run=subprocess.run([w/'audio',folder/'objects'],input=raw,text=True,timeout=40,capture_output=True)
(folder/'stderr.log').write_text(run.stderr)
(folder/'stdout.log').write_text(run.stdout)
print(folder.name,'exit',run.returncode,run.stderr[-290:],flush=True)
assert not run.returncode and not run.stderr
out={k:dict(sha=cases[k]['sha'],**json.loads(s)) for k,s in zip(items,run.stdout.splitlines(),strict=True)}
(w/'resolved.json').open('x').write(json.dumps(out,ensure_ascii=False))
for key,row in out.items():
    print(key,row['http_status'],row['normalized']['messages'])
