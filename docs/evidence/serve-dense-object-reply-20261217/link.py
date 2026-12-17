"""Use the exact server archive from the preceding TLS run."""
from pathlib import Path
import json,os,shlex,subprocess,hashlib
w=Path(__file__).resolve().parent
root=w.parents[1]
parent=w
native=w.parent/'serve-storage-guard-release-20261216/primary/source/build/production'
previous=root/'docs/evidence/serve-responses-generation-graph-20261217'
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
os.environ['TMPDIR']=str(w)
pins=read(w/'native.json')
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
from concurrent.futures import ThreadPoolExecutor
src=root/'docs/evidence'/w.name/'probe.cpp'
original=root/'docs/evidence/serve-object-write-budget-20261215'
tests=[original/'driver.cpp',root/'src/server/object_store.cpp',root/'src/server/object_worker.cpp',
       root/'src/server/grammar_process.cpp']+[
    root/('tests/server_'+k+'_test.cpp') for k in ('object_store','application_payload','conversation_api',
                                                  'conversation_state','grammar_process')]
groups={'probe':[src],'unit':tests}
def build(p):
    obj=w/(p.name+'.o')
    flags=[*args,'-Wall','-Wextra','-Werror']
    if p in tests:
        flags.extend(['-I'+str(root/'tests'),'-UQ4T_ENABLE_XGRAMMAR'])
        if p.name!='driver.cpp':flags.append('-DQ4T_GRAMMAR_PROCESS_TESTS=1')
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
sources=[p for paths in groups.values() for p in paths]
with ThreadPoolExecutor(5) as pool:
    objects=list(pool.map(build,sources))
    libs=list(pool.map(lambda row:link(*row),groups.items()))
assert all(row==libs[0] for row in libs)
record=dict(source_manifest=sha(source),engine=pins['engine'],linked=libs[0],inputs=len(read(source)),
    probe_sha256=sha(w/'probe'),unit_sha256=sha(w/'unit'),
    sources={str(p.relative_to(root)):sha(p) for p in sources},
    objects={p.name:sha(p) for p in objects})
(w/'link.json').write_text(json.dumps(record,indent=2)+'\n')
