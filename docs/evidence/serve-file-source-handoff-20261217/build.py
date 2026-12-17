"""Use the exact server archive from the preceding TLS run."""
from pathlib import Path
import json,os,shlex,subprocess,hashlib
here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
parent=w.parent/'serve-file-list-memory-20261217'
native=w.parent/'serve-combined-delivery-20261217/primary/source/build/production'
previous=here.parent/'serve-file-recovery-20261217'
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
os.environ['TMPDIR']=str(w)
import gzip
pins=read(here.parent/parent.name/'native.json')
assert pins==read(parent/'native.json')
assert not (w/'host').exists()
gen=parent/'identity/generated'
source=gen/'q4t/server/chat_protocol_sources.json'
assert sha(source)==pins['source_manifest']
assert len(read(source))==1157 and all(sha(root/k)==v for k,v in read(source).items())
server=w/'libq4t_server.a'
if not server.exists():
    subprocess.run(['zstd','-qd',parent/(server.name+'.zst'),'-o',server],check=True)
assert sha(server)==pins['server']
commands=subprocess.check_output(['ninja','-t','commands','q4t_contract_probe'],cwd=native,text=True).splitlines()
recipe=shlex.split(next(c for c in commands if ' -c ' in c and c.endswith('contract_probe.cpp')))
args=['/usr/bin/g++-14','-I'+str(gen),'-I'+str(root),'-I'+str(root/'include')]
skip=False
for a in recipe[1:-1]:
    if skip:skip=False;continue
    if a in ('-MF','-MT','-o','-c'):skip=True;continue
    if a in ('-MD','-fmodules-ts') or a.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    args.append(a)
from concurrent.futures import ThreadPoolExecutor
tests=[root/'tests/files_api_fixture.cpp',previous/'host.cpp']
groups={'host':tests}
def build(p):
    obj=w/(p.name+'.o')
    flags=[*args,'-DQ4T_RECEIPT_OPTIONS','-Wall','-Wextra','-Werror']

    stamp=obj.with_suffix('.stamp')
    key=hashlib.sha256((sha(p)+sha(source)+str(flags)).encode()).hexdigest()
    if not obj.exists() or not stamp.exists() or stamp.read_text()!=key+sha(obj):
        subprocess.run([*flags,'-c',p,'-o',obj],cwd=native,check=True)
        stamp.write_text(key+sha(obj))
    return obj
def link(key,paths):
    out=w/key
    libs={}
    cmd=[]
    for arg in shlex.split(commands[-1])[2:-2]:
        if arg.startswith('-Wl,--dependency-file='):continue
        if arg.endswith('contract_probe.cpp.o'):
            cmd.extend(w/(p.name+'.o') for p in paths)
            continue
        if arg=='q4t_contract_probe':arg=out
        elif arg=='libq4t_server.a':
            libs[arg]=sha(server)
            arg=server
        elif arg.endswith('.a'):libs[arg]=sha(native/arg)
        cmd.append(arg)
    assert libs==json.loads(gzip.decompress((here.parent/parent.name/'unit.json.gz').read_bytes()))['candidate-link']['linked']
    subprocess.run(cmd,cwd=native,check=True)
    print(key,sha(out),flush=True)
    return libs
sources=[p for paths in groups.values() for p in paths]
with ThreadPoolExecutor(5) as pool:
    objects=list(pool.map(build,sources))
    libs=list(pool.map(lambda row:link(*row),groups.items()))
assert all(row==libs[0] for row in libs)
record=dict(source_manifest=sha(source),engine=pins['engine'],linked=libs[0],inputs=len(read(source)),
    binary=sha(w/'host'),
    sources={str(p.relative_to(root)):sha(p) for p in sources},
    objects={p.name:sha(p) for p in objects})
(w/'host-link.json').write_text(json.dumps(record,indent=2)+'\n')
assert server.is_file() and not server.is_symlink() and server.stat().st_nlink==1
assert subprocess.run(['fuser','-s',server]).returncode==1
with subprocess.Popen(['zstd','-qdc',parent/(server.name+'.zst')],stdout=subprocess.PIPE) as proc:
    assert hashlib.file_digest(proc.stdout,'sha256').hexdigest()==pins['server'] and proc.wait()==0
assert sha(server)==pins['server']
server.unlink()
old=json.loads(gzip.decompress((previous/'build.json.gz').read_bytes()))
prior=w/'prior'
subprocess.run(['zstd','-qd',w.parent/previous.name/'host.zst','-o',prior],check=True)
assert sha(prior)==old['links']['host']['binary']!=sha(w/'host')
assert sha(parent/'q4t-ingress')==old['ingress']['binary']
print('earlier',sha(prior),'ingress',sha(parent/'q4t-ingress'))
