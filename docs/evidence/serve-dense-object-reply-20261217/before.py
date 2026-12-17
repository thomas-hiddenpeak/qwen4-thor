"""Use the exact server archive from the preceding TLS run."""
from pathlib import Path
import json,os,shlex,subprocess,hashlib
w=Path(__file__).resolve().parent
root=w.parents[1]
parent=w.parent/'serve-invocation-type-20261217'
native=w.parent/'serve-storage-guard-release-20261216/primary/source/build/production'
previous=root/'docs/evidence/serve-responses-generation-graph-20261217'
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
os.environ['TMPDIR']=str(w)
pins=read(root/'docs/evidence'/parent.name/'native.json')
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
src=root/'docs/evidence'/w.name/'probe.cpp'
target=w/'baseline'
obj=w/'probe.o'
subprocess.run([*args,'-Wall','-Wextra','-Werror','-c',src,'-o',obj],cwd=native,check=True)
link=[]
libs={}
for arg in shlex.split(commands[-1])[2:-2]:
    if arg.startswith('-Wl,--dependency-file='):continue
    if arg.endswith('contract_probe.cpp.o'):arg=obj
    elif arg=='q4t_contract_probe':arg=target
    elif arg=='libq4t_server.a':
        libs[arg]=sha(server)
        arg=server
    elif arg.endswith('.a'):
        libs[arg]=sha(native/arg)
    link.append(arg)
assert libs==read(previous/'recheck-build.json')['linked']|{server.name:pins['server']}
subprocess.run(link,cwd=native,check=True)
(w/'before-link.json').write_text(json.dumps(dict(source_manifest=sha(source),engine=pins['engine'],linked=libs,
    probe_source=sha(src),probe_sha256=sha(target),inputs=len(read(source))),indent=2)+'\n')
print('probe',sha(target))
