import json,sys,subprocess,shlex,hashlib,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
w=Path(__file__).resolve().parent
root=w.parents[1]
stage='serve-storage-guard-release-20261216'
prod=w.parent/stage/'primary/source/build/production'
e=root/'docs/evidence'/stage
load=lambda p:json.loads(p.read_bytes())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
os.environ['TMPDIR']=str(w)
base=load(e/'registration/packages.json')['primary']
source=prod/'generated/q4t/server/chat_protocol_sources.json'
d=load(source)
record=load(e/'primary-linked.json')
assert sha(prod/'q4t')==record['engine']==base['binary']
assert len(d)==1152 and sha(source)==load(e/'primary-incremental.json')['source_manifest']
changes={k:sha(root/k) for k,v in d.items() if sha(root/k)!=v}
mode='audio'
main=w.parent/'serve-dense-json-admission-20261217'
gen=main/'identity/generated'
candidate=load(gen/'q4t/server/chat_protocol_sources.json')
assert candidate.keys()-d.keys()=={'src/server/stored_read.h','src/server/stored_write.cpp','include/q4t/server/stored_write.h','src/server/response_checkpoint.h'} and d.keys()<=candidate.keys()
assert {k:sha(root/k) for k in candidate}==candidate
changes.update({k:candidate[k] for k in candidate.keys()-d.keys()})
commands=subprocess.check_output(['ninja','-t','commands','q4t_contract_probe'],cwd=prod,text=True).splitlines()
recipe=shlex.split(next(c for c in commands if ' -c ' in c and c.endswith('contract_probe.cpp')))
args=[]
skip=False
for a in recipe[:-1]:
    if skip:skip=False;continue
    if a in ('-MF','-MT','-o','-c'):skip=True;continue
    if a in ('-MD','-fmodules-ts') or a.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    args.append(a)
args=[args[0],'-I'+str(root),'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror']
def run(argv):subprocess.run(argv,cwd=prod,check=True)
src=[w/'audio.cpp']
built=load(main/'native.json')
with (w/'libq4t_server.a').open('xb') as lib:
    subprocess.run(['zstd','-dqc',main/'libq4t_server.a.zst'],stdout=lib,check=True)
assert built['server']==sha(w/'libq4t_server.a')
args=['/usr/bin/g++-14','-I'+str(gen),*args[1:],'-DQ4T_GRAMMAR_PROCESS_TESTS=1']
def build(p):
    obj=w/(p.name+'.o')
    stamp=w/(p.name+'.stamp')
    key=hashlib.sha256((sha(p)+sha(gen/'q4t/server/chat_protocol_sources.json')+str(args)).encode()).hexdigest()
    if not (obj.exists() and stamp.exists() and stamp.read_text()==key+sha(obj)):
        run([*args,'-c',p,'-o',obj])
        stamp.write_text(key+sha(obj))
    return obj
with ThreadPoolExecutor(6) as pool:objects=list(pool.map(build,src))
libs={}
target=w/mode
link=[]
for arg in shlex.split(commands[-1])[2:-2]:
    if arg.startswith('-Wl,--dependency-file='):continue
    if arg.endswith('contract_probe.cpp.o'):
        link.extend(objects);continue
    if arg=='q4t_contract_probe':arg=target
    elif arg=='libq4t_server.a':
        libs[arg]=built['server']
        arg=w/arg
    elif arg.endswith('.a'):
        libs[arg]=sha(prod/arg)
        assert libs[arg]==record['libraries'][arg],arg
    link.append(arg)
run(link)
(w/(mode+'-build.json')).write_text(json.dumps(dict(compiler=args[0],source_manifest=sha(gen/'q4t/server/chat_protocol_sources.json'),inputs=len(candidate),
    previous=base['binary'],changed=changes,linked=libs,test_sources={p.name:sha(p) for p in src},sha256=sha(target)),indent=2)+'\n')
print(mode,sha(target),len(libs))

(w/'libq4t_server.a').unlink()
