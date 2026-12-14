"""Recompile HTTP listener and the native protocol identity."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, re, shlex, shutil, subprocess, sys

stage=Path(__file__).resolve().parent
root=stage.parents[1]
previous=stage.parent/'serve-optional-high-20261214'
earlier=stage.parent/'serve-observer-mov-release-20261213'
old=earlier/'primary/source'
native=old/'build/production'
base=stage.parent/'serve-chat-audio-cache-20261214/retained'
docs=root/'docs/evidence'
probe='q4t_contract_probe'
def read(f):return json.loads(f.read_bytes())
def sha(f):
    with f.open('rb') as data:return hashlib.file_digest(data,'sha256').hexdigest()
def run(args):subprocess.run(args,cwd=native,check=True)
def output(args):return subprocess.check_output(args,cwd=native,text=True)
def save(path,record):path.write_text(json.dumps(record,indent=2)+'\n')
manifest=read(earlier/'retained-objects/serve-observer-mov-release-20261213-primary/manifest.json')
assert sha(native/'q4t')==manifest['runtime']
known=read(docs/'serve-optional-high-20261214/native.json')
lib=stage/'libq4t_server.a'
original=previous/lib.name
assert sha(original)==known['lib'] and sha(previous/'q4t')==known['candidate_engine']
frozen=previous/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(frozen)==known['candidate_sources_sha256']
gen=previous/'identity/generated'
recipes,links,dependents={},{},set()
for target in ('q4t','q4t_ingress'):
    lines=output(['ninja','-t','commands',target]).splitlines()
    for line in lines:
        if ' -c ' not in line: continue
        row=shlex.split(line)
        if '-c' in row and '-o' in row: recipes[row[row.index('-o')+1]]=row
    ends=shlex.split(lines[-1]);assert ends[:2]==[':','&&'] and ends[-2:]==['&&',':']
    links[target]=ends[2:-2]
headers=('/q4t/server/chat_protocol_identity.h',)
for line in output(['ninja','-t','deps']).splitlines():
    if line and not line.startswith(' '):obj=line.split(':',1)[0]
    elif line.strip().endswith(headers) and obj in recipes:
        dependents.add(obj)
server_prefix='CMakeFiles/q4t_server.dir/'
runtime='libq4t_runtime.a'
dependents.add(server_prefix+'src/server/chat_http.cpp.o')
for folder in ['server','service']:
    for f in (root/'src'/folder).glob('*.cpp'):
        if any(('#include "'+v.lstrip('/').removeprefix('src/server/')+'"') in f.read_text() for v in headers):
            dependents.update(v for v in recipes if v.endswith('.dir/'+str(f.relative_to(root))+'.o'))
assert dependents<=recipes.keys()
plan=read(stage/'direct-plan.json')
assert not plan['rebuild_direct'] and not plan['reuse_direct']
external={v for v in dependents if not v.startswith(server_prefix)}
assert not external,external
save(stage/'external.json',sorted(external))
extra=stage.parent/'serve-sip-recovery-20261214'/'retained'
expected=known['retained']|{runtime:known['runtime_rebuild']['candidate']}|plan['reuse_direct']
direct=stage.parent/'serve-isolated-worker-memory-20261214'
mapping={v:next(p/v for p in (base,extra,direct,previous)
                if (p/v).is_file() and sha(p/v)==expected[v]) for v in expected}
assert all(sha(f)==expected[v] for v,f in mapping.items())
retained=set(mapping)
assert retained|external=={v for cmd in links.values() for v in cmd if v in manifest['files'] and v!=lib.name}
def compile_one(obj):
    source=root/'tools/serve_reliability/http_pressure_probe.cpp'
    destination=stage/'probe.o'
    destination.parent.mkdir(exist_ok=True,parents=True)
    args=[];skip=False
    for arg in recipes[obj]:
        if skip:skip=False;continue
        if arg in ('-c','-o','-MF','-MT'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        args.append(arg)
    run([args[0],'-I'+str(gen),'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror','-c',source,'-o',destination])
    print('compiled',obj,flush=True)
    return destination

if not (stage/'probe.o').exists() or (stage/'probe.o').stat().st_mtime_ns<(root/'tools/serve_reliability/http_pressure_probe.cpp').stat().st_mtime_ns:
    compile_one(server_prefix+'src/server/chat_http.cpp.o')
before = sys.argv[1]=='before'
source=previous if before else stage
args=[]
for part in links['q4t']:
    if part.startswith('-Wl,--dependency-file='):continue
    if part.endswith('/main.cpp.o'):args.extend(['-Wl,--wrap=accept4','-Wl,--wrap=poll',stage/'probe.o']);continue
    if part in ('CMakeFiles/q4t.dir/src/server/serve_diagnostics.cpp.o','CMakeFiles/q4t.dir/src/service/live_worker_exec.cpp.o'):continue
    if part=='q4t':part=stage/('pressure-'+sys.argv[1])
    elif part==lib.name:part=source/lib.name
    elif part in retained:part=mapping[part]
    args.append(part)
run(args)
