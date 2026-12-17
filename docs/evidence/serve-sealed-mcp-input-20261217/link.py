"""Use the exact server archive from the preceding TLS run."""
from pathlib import Path
import json,os,shlex,subprocess,hashlib
here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
parent=w.parent/'serve-dense-object-reply-20261217'
native=w.parent/'serve-storage-guard-release-20261216/primary/source/build/production'
previous=root/'docs/evidence/serve-responses-generation-graph-20261217'
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
os.environ['TMPDIR']=str(w)
pins=read(here.parent/parent.name/'native.json')
gen=parent/'identity/generated'
source=gen/'q4t/server/chat_protocol_sources.json'
assert sha(source)==pins['source_manifest']
assert len(read(source))==1156 and all(sha(root/k)==v for k,v in read(source).items())
server=parent/'libq4t_server.a'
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

def build(p):
    obj=w/(p.name+'.o')
    flags=[*args,'-Wall','-Wextra','-Werror']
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
    assert libs==read(previous/'recheck-build.json')['linked']|{server.name:pins['server']}
    subprocess.run(cmd,cwd=native,check=True)
    print(key,sha(out),flush=True)
    return libs

src=here/'resolve.cpp'
obj=build(src)
libs=link('resolve',[src])
with (w/'link.json').open('x') as output:
    json.dump(dict(inputs=len(read(source)),manifest=sha(source),libs=libs,probe=sha(w/'resolve'),
                   source=sha(src),obj=sha(obj)),output)
