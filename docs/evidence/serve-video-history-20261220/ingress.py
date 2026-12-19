"""Relink the native ingress with production flags using the candidate tree."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,json,os,re,shlex,subprocess
here=Path(__file__).resolve().parent
root=here.parents[1]
stage='serve-combined-delivery-20261217'
prod=here.parent/stage/'primary/source/build/production'
out=here/'ingress-obj';out.mkdir(exist_ok=True)
os.environ['TMPDIR']=str(out)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(args):
    subprocess.run(args,cwd=out,check=True)
lines=subprocess.check_output(['ninja','-t','commands','q4t-ingress'],cwd=prod,text=True).splitlines()
commands=[shlex.split(row) for row in lines if ' -c ' in row]
print("recipes",len(commands),flush=True);assert len(commands)>=20
def build(cmd):
    source=Path(cmd[-1]).relative_to(prod.parents[1])
    dest=out/cmd[cmd.index('-o')+1]
    dest.parent.mkdir(exist_ok=True,parents=True)
    key=str(dest.relative_to(out))
    assert not dest.exists() or dest.stat().st_nlink==1
    args=[];skip=False
    for arg in cmd[:-1]:
        if skip:skip=False;continue
        if arg in ('-MF','-MT','-o','-c'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        if arg.startswith('-I') and '/source/' in arg:continue
        args.append(arg)
    run([args[0],'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror','-MMD','-MF',str(dest)+'.d','-c',root/source,'-o',dest])
    deps=Path(str(dest)+'.d').read_text().replace('\\\n',' ').split()[1:]
    local={str(p.relative_to(root)):sha(p) for dep in deps for p in [Path(dep).resolve()] if p.is_relative_to(root)}
    assert str(source) in local and not any(k.startswith('build/') for k in local)
    return str(dest.relative_to(out)),dict(object=sha(dest),inputs=local)
with ThreadPoolExecutor(5) as pool:
    objects=dict(pool.map(build,commands))
for row in lines:
    if '&& /usr/bin/ar qc' in row:
        argv=shlex.split(row.split(' && ')[2])
        assert argv[0]=='/usr/bin/ar' and all(f in objects for f in argv[3:]),argv
        run([argv[0],'rcsD',*argv[2:]])
link=shlex.split(lines[-1])[2:-2]
assert all(f in objects for f in link if f.endswith('.o'))
run([str(here/'q4t-ingress') if arg=='q4t-ingress' else arg for arg in link if not arg.startswith('-Wl,--dependency-file=')])
prod_receipt=json.load(open(root/'docs/evidence'/stage/'registration/packages.json'))['primary']
meta=dict(binary=sha(here/'q4t-ingress'),prior=prod_receipt['ingress_sha256'],objects=objects)
assert meta['binary']!=meta['prior']
(here/'ingress.json').write_text(json.dumps(meta,indent=2)+'\n')
print('ingress',len(objects),meta['binary'])
