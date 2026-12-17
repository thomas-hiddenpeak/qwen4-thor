"""Link a CPU-only test entry and planner probe with source-verified overlays."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json, os, shlex, subprocess, sys
from pathlib import Path

here=Path(__file__).resolve().parent
root=here.parents[2]
w=root/'build'/here.name
parent=w.parent/'serve-dense-json-admission-20261217'
prod=w.parent/'serve-storage-guard-release-20261216/primary/source/build/production'
previous=here.parent/'serve-responses-generation-graph-20261217'
os.environ['TMPDIR']=str(w)
read=lambda p:json.loads(p.read_bytes())
sha=lambda p:sha256(p.read_bytes()).hexdigest()
baseline=read(previous/'recheck-build.json')
gen=parent/'identity/generated'
source=gen/'q4t/server/chat_protocol_sources.json'
assert sha(source)==baseline['source_manifest']
mode=sys.argv[1]
assert mode in ('before','after')
changes=['src/server/responses_mcp_binding.cpp']
headers=[]
if mode=='after':
    changes.extend(['src/server/conversation_api.cpp','src/server/conversation_state.cpp','src/server/tool_result_contracts.cpp'])
    headers.append('include/q4t/server/tool_result_contracts.h')
manifest=read(source)
changed={p:[old,sha(root/p)] for p,old in manifest.items() if sha(root/p)!=old}
assert changed.keys()==set(changes+headers), changed.keys()
server=w/'parent.a'
if not server.exists():
    with server.open('xb') as f:subprocess.run(['zstd','-dqc',parent/'libq4t_server.a.zst'],stdout=f,check=True)
assert sha(server)==baseline['linked']['libq4t_server.a']
commands=subprocess.check_output(['ninja','-t','commands','q4t_contract_probe'],cwd=prod,text=True).splitlines()
recipe=shlex.split(next(c for c in commands if ' -c ' in c and c.endswith('contract_probe.cpp')))
args=['/usr/bin/g++-14','-I'+str(gen),'-I'+str(root),'-I'+str(root/'include')]
skip=False
for a in recipe[1:-1]:
    if skip:skip=False;continue
    if a in ('-MF','-MT','-o','-c'):skip=True;continue
    if a in ('-MD','-fmodules-ts') or a.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    args.append(a)
args.extend(['-Wall','-Wextra','-Werror','-DQ4T_GRAMMAR_PROCESS_TESTS=1'])
def run(argv):subprocess.run(argv,cwd=prod,check=True)
def build(p):
    obj=w/(p.name+'.o')
    stamp=w/(p.name+'.stamp')
    key=sha256((sha(p)+sha(source)+str(args)+str(changed)).encode()).hexdigest()
    if not (obj.exists() and stamp.exists() and stamp.read_text()==key+sha(obj)):
        run([*args,'-c',p,'-o',obj])
        stamp.write_text(key+sha(obj))
    return obj
sources=[root/c for c in changes]+[here/'probe.cpp']
if mode=='after':
    sources+=[here/'entry.cpp',root/'src/server/object_store.cpp',root/'src/server/object_worker.cpp']+[root/('tests/server_'+name+'_test.cpp') for name in
        ('tool_result','conversation_api','conversation_state','responses_tool_discovery','responses_tool_search')]
with ThreadPoolExecutor(4) as pool:
    objects=list(pool.map(build,sources))
shared=objects[:len(changes)]
probe,*tests=objects[len(changes):]
groups=[(mode,[probe])]
if tests:groups.append(('unit',tests))
records=dict(changed=changed,inputs=len(manifest),source_manifest=sha(source),compiler=args[0],
             sources={str(p.relative_to(root)):sha(p) for p in sources},
             objects={p.name:sha(p) for p in objects})
for key,group in groups:
    target=w/key
    link=[]
    libs={}
    for arg in shlex.split(commands[-1])[2:-2]:
        if arg.startswith('-Wl,--dependency-file='):continue
        if arg.endswith('contract_probe.cpp.o'):
            link.extend([*shared,*group]);continue
        if arg=='q4t_contract_probe':arg=target
        elif arg=='libq4t_server.a':
            libs[arg]=sha(server)
            arg=server
        elif arg.endswith('.a'):
            libs[arg]=sha(prod/arg)
        link.append(arg)
    assert libs==baseline['linked'] and all(link.index(o)<link.index(server) for o in shared)
    run(link)
    records['linked']=libs
    records[key]=sha(target)
    print(key,records[key])
(w/(mode+'-build.json')).write_text(json.dumps(records,indent=2)+'\n')
