"""Recompile optional memory accounting and the native protocol identity."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, re, shlex, shutil, subprocess, sys

stage=Path(__file__).resolve().parent
root=stage.parents[1]
previous=stage.parent/'serve-worker-inheritance-20261214'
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
known=read(docs/'serve-worker-inheritance-20261214/native.json')
lib=stage/'libq4t_server.a'
original=previous/lib.name
assert sha(original)==known['lib'] and sha(previous/'q4t')==known['candidate_engine']
frozen=previous/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(frozen)==known['candidate_sources_sha256']
overlay=stage/'overlay';overlay.mkdir(exist_ok=True)
for folder in ('cmake','src','include','third_party','dataflow-engine','tools'):
    if not (overlay/folder).exists() and (root/folder).is_dir():(overlay/folder).symlink_to(root/folder)
(overlay/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 4.0)\nproject(ScopedProtocol LANGUAGES NONE)\ninclude(cmake/ChatProtocolIdentity.cmake)\n')
run(['cmake','-S',overlay,'-B',stage/'identity'])
gen=stage/'identity/generated'
current=read(gen/'q4t/server/chat_protocol_sources.json')
old_id=read(frozen)
changed={k:[old_id[k],current[k]] for k in current if current[k]!=old_id[k]}
assert len(current)==1152 and set(current)==set(old_id)
assert list(changed)==['src/runtime/system_memory.cpp']
protocol=re.search('kProtocol\\[\\] = "(\\w{64})"',(gen/'q4t/server/chat_protocol_identity.h').read_text())[1]
print('protocol',protocol,'changed',changed,flush=True)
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
runtime_obj='CMakeFiles/q4t_runtime.dir/src/runtime/system_memory.cpp.o'
assert runtime_obj in recipes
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
expected=known['retained']|plan['reuse_direct']
direct=stage.parent/'serve-isolated-worker-memory-20261214'
mapping={v:next(p/v for p in (base,extra,direct,previous)
                if (p/v).is_file() and sha(p/v)==expected[v]) for v in expected}
assert all(sha(f)==expected[v] for v,f in mapping.items())
retained=set(mapping)
assert retained|external=={v for cmd in links.values() for v in cmd if v in manifest['files'] and v!=lib.name}
def compile_one(obj):
    source=root/obj.split('.dir/',1)[1][:-2]
    destination=stage/obj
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
runtime_path=stage/runtime
shutil.copyfile(mapping[runtime],runtime_path)
runtime_build=compile_one(runtime_obj)
def member(lib, name):
    return hashlib.sha256(subprocess.check_output(['ar','p',lib,name])).hexdigest()
assert output(['ar','t',runtime_path]).splitlines()==['memory_budget.cpp.o','system_memory.cpp.o']
run(['ar','rcsD',runtime_path,runtime_build])
assert output(['ar','t',runtime_path])==output(['ar','t',mapping[runtime]])
assert member(runtime_path,'memory_budget.cpp.o')==member(mapping[runtime],'memory_budget.cpp.o')
assert member(runtime_path,'system_memory.cpp.o')==sha(runtime_build)
save(stage/'runtime.json',dict(parent=sha(mapping[runtime]),candidate=sha(runtime_path),
     prior_member=member(mapping[runtime],'system_memory.cpp.o'),built_member=sha(runtime_build),
     unchanged_member=member(runtime_path,'memory_budget.cpp.o')))
print('rebuilding',len(dependents),flush=True)
with ThreadPoolExecutor(max_workers=8) as pool:
    objects=list(pool.map(compile_one,sorted(dependents)))
members=output(['ar','t',original]).splitlines()
server=[stage/v for v in sorted(dependents) if v.startswith('CMakeFiles/q4t_server.dir/')]
assert all(members.count(p.name)==1 for p in server)
assert len({p.name for p in server})==len(server)
shutil.copyfile(original,lib)
run(['ar','rcsD',lib,*server])
for target,name in [('q4t_ingress','q4t-ingress'),('q4t','q4t')]:
    args=[]
    for part in links[target]:
        if part.startswith('-Wl,--dependency-file='): continue
        if part in dependents or part==name:part=stage/part
        elif part==lib.name:part=lib
        elif part==runtime:part=runtime_path
        elif part in retained:part=mapping[part]
        args.append(part)
    run(args)
assert sha(stage/'q4t-ingress')==known['ingress']
assert {v:sha(f) for v,f in mapping.items()}==expected
for sub in ('hosted-shell','q4t-regex'):
    if not (stage/sub).exists() and (native/sub).is_dir():(stage/sub).symlink_to(native/sub)
issued=read(docs/'serve-inference-contract-release-20261214/issued.json')
save(stage/'native.json',dict(candidate_protocol=protocol,candidate_engine=sha(stage/'q4t'),
     candidate_path=str((stage/'q4t').relative_to(root)),ingress=sha(stage/'q4t-ingress'),
     registered_782=issued['publication']['engine'],prior=known['candidate_engine'],
     prior_protocol=known['candidate_protocol'],changed=changed,native_inputs=len(current),
     recompiled=sorted(dependents|{runtime_obj}),lib=sha(lib),previous_archive=sha(original),
     runtime_rebuild=read(stage/'runtime.json'),
     candidate_sources_sha256=sha(gen/'q4t/server/chat_protocol_sources.json'),
     retained={v:sha(f) for v,f in mapping.items() if v!=runtime}))
workers=read(docs/'serve-live-worker-memory-20261214/workers.json')['binaries']
for name,pin in workers.items():
    assert (direct/name).is_file() and sha(direct/name)==pin
    if not (stage/name).exists():shutil.copy2(direct/name,stage/name)
    assert sha(stage/name)==pin
print('built',sha(stage/'q4t'))
