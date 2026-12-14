"""Recompile background Responses admission and the native protocol identity."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, re, shlex, shutil, subprocess, sys

stage=Path(__file__).resolve().parent
root=stage.parents[1]
previous=stage.parent/'serve-responses-parse-memory-20261215'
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
known=read(docs/'serve-responses-parse-memory-20261215/native.json')
lib=stage/'libq4t_server.a'
original=previous/lib.name
assert sha(original)==known['lib'] and sha(previous/'q4t')==known['candidate_engine']
frozen=previous/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(frozen)==known['candidate_sources_sha256']
overlay=stage/'overlay';overlay.mkdir(exist_ok=True)
for folder in ('cmake','src','include','third_party','dataflow-engine','tools'):
    if not (overlay/folder).exists() and (root/folder).is_dir():(overlay/folder).symlink_to(root/folder)
(overlay/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 4.0)\nproject(ScopedProtocol LANGUAGES NONE)\ninclude(cmake/ChatProtocolIdentity.cmake)\n')
assert sha(lib)==read(stage/'native.json')['lib']
gen=stage/'identity/generated'
current=read(gen/'q4t/server/chat_protocol_sources.json')
old_id=read(frozen)
changed={k:[old_id[k],current[k]] for k in current if current[k]!=old_id[k]}
assert len(current)==1152 and set(current)==set(old_id)
assert sorted(changed)==['include/q4t/server/responses_execution.h', 'include/q4t/server/responses_jobs.h', 'src/server/chat_metrics.cpp', 'src/server/chat_preflight.cpp', 'src/server/chat_server.cpp', 'src/server/responses_execution.cpp', 'src/server/responses_jobs.cpp'],sorted(changed)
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
headers=tuple('/'+v.removeprefix('include/') for v in changed if v.endswith('.h'))+('/q4t/server/chat_protocol_identity.h',)
for line in output(['ninja','-t','deps']).splitlines():
    if line and not line.startswith(' '):obj=line.split(':',1)[0]
    elif line.strip().endswith(headers) and obj in recipes:
        dependents.add(obj)
server_prefix='CMakeFiles/q4t_server.dir/'
runtime='libq4t_runtime.a'

for folder in ['server','service']:
    for f in (root/'src'/folder).glob('*.cpp'):
        if any(('#include "'+v.lstrip('/').removeprefix('src/server/')+'"') in f.read_text() for v in headers):
            dependents.update(v for v in recipes if v.endswith('.dir/'+str(f.relative_to(root))+'.o'))
targets={root/p for p in changed if p.endswith('.h')}
targets.add(stage/'identity/generated/q4t/server/chat_protocol_identity.h')
cache={}
def edges(p):
    if p not in cache:
        cache[p]=set()
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"',p.read_text(errors='ignore'),re.M):
            for base in (p.parent,stage/'identity/generated',root/'include',root/'src',root):
                q=(base/name).resolve()
                if not q.is_relative_to(root) or q.is_relative_to(root/'reference'): continue
                if q.is_file():
                    cache[p].add(q)
                    break
    return cache[p]
def affected(p):
    seen=set()
    stack=[p]
    while stack:
        v=stack.pop()
        if v in targets:return True
        if v in seen:continue
        seen.add(v)
        stack.extend(edges(v))
    return False
for obj in recipes:
    if '.dir/src/' in obj and obj.endswith('.o'):
        file=root/obj.split('.dir/',1)[1][:-2]
        if file.is_file() and (affected(file) or str(file.relative_to(root)) in changed):dependents.add(obj)
assert dependents<=recipes.keys()
plan=read(stage/'direct-plan.json')
assert not plan['rebuild_direct']
external={v for v in dependents if not v.startswith(server_prefix)}
assert external=={'CMakeFiles/q4t.dir/src/main.cpp.o'} and len(plan['reuse_direct'])==6 and external<=plan['reuse_direct'].keys(), external
save(stage/'external.json',sorted(external))
extra=stage.parent/'serve-sip-recovery-20261214'/'retained'
expected={v:pin for v,pin in (known['retained']|plan['reuse_direct']).items() if v not in external}
direct=stage.parent/'serve-isolated-worker-memory-20261214'
mapping={v:next(p/v for p in (base,extra,direct,stage.parent/'serve-optional-high-20261214',previous)
                if (p/v).is_file() and sha(p/v)==expected[v]) for v in expected}
assert all(sha(f)==expected[v] for v,f in mapping.items())
retained=set(mapping)
assert retained|external=={v for cmd in links.values() for v in cmd if v in manifest['files'] and v!=lib.name}
def unit(stem):
    dest=stage/(stem+'.o')
    if stem!='server_responses_jobs_test':
        assert dest.is_file()
        return dest
    args=[];skip=False
    for arg in recipes[server_prefix+'src/server/chat_http.cpp.o']:
        if skip:skip=False;continue
        if arg in ('-c','-o','-MF','-MT'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        args.append(arg)
    run([args[0],'-I'+str(gen),'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror',
         '-UQ4T_ENABLE_XGRAMMAR',*(['-DQ4T_GRAMMAR_PROCESS_TESTS'] if stem in {'server_batch_execution_test','server_responses_jobs_test','responses_jobs','object_store','object_worker','grammar_process'} else []),'-I'+str(root/'tests'),'-c',(docs/'serve-batch-memory-20261215' if stem in {'driver','restore'} else root/'src/server' if stem in {'responses_jobs','object_store','object_worker','grammar_process'} else root/'tests')/(stem+'.cpp'),'-o',dest])
    return dest
with ThreadPoolExecutor(max_workers=3) as pool:
    objects=list(pool.map(unit, ['driver','server_responses_jobs_test','server_batch_execution_test','object_store','object_worker','grammar_process','responses_jobs']))
args=[]
for part in links['q4t']:
    if part.startswith('-Wl,--dependency-file='):continue
    if part.endswith('/main.cpp.o'):args.extend(objects);continue
    if part in ('CMakeFiles/q4t.dir/src/server/serve_diagnostics.cpp.o','CMakeFiles/q4t.dir/src/service/live_worker_exec.cpp.o'):continue
    if part=='q4t':part=stage/'http-tests'
    elif part==lib.name:part=lib
    elif part in retained:part=mapping[part]
    args.append(part)
run(args)
