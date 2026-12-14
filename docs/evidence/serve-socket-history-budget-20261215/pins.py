import sys,hashlib,json,subprocess
from pathlib import Path
sys.path.insert(0,'.')
from tools.serve_protocol import build_contract as b
wr=Path(__file__).parent
inv=Path("tools/serve_audit/inventory.json")
txt=inv.read_text()
x=json.loads(txt)['sources_sha256']
for name in subprocess.check_output(["git","diff","--name-only"],text=True).splitlines():
    if name in x:
        old=x[name];new=hashlib.sha256(Path(name).read_bytes()).hexdigest()
        if old==new:continue
        needle=json.dumps(name)+": "+json.dumps(old)
        assert txt.count(needle)==1
        txt=txt.replace(needle,needle.replace(old,new))
        print('inventory',name)
inv.write_text(txt)
p=Path('docs/serve-input-semantics-v1.json')
a=json.loads(subprocess.check_output(['git','show','HEAD:'+str(p)]));c=b.semantics()
assert dict(a,sources_sha256=c['sources_sha256'])==c
delta={k:[v,c['sources_sha256'][k]] for k,v in a['sources_sha256'].items() if v!=c['sources_sha256'][k]}
print('semantics',list(delta))
(wr/'semantics.json').write_text(json.dumps(delta,indent=2)+'\n')
b.publish(p,c,False)
