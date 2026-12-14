"""Recompile the object mutation budget and the native protocol identity."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, re, shlex, shutil, subprocess, sys

stage=Path(__file__).resolve().parent
root=stage.parents[1]
previous=stage.parent/'serve-object-reply-budget-20261215'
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
known=read(docs/'serve-object-reply-budget-20261215/native.json')
lib=stage/'libq4t_server.a'
original=previous/lib.name
assert sha(original)==known['lib'] and sha(previous/'q4t')==known['candidate_engine']
frozen=previous/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(frozen)==known['candidate_sources_sha256']
gen=stage/'identity/generated' if (stage/'identity/generated').is_dir() else previous/'identity/generated'
recipes,links,dependents={},{},set()
for target in ('q4t','q4t_ingress'):
    lines=output(['ninja','-t','commands',target]).splitlines()
    for line in lines:
        if ' -c ' not in line: continue
        row=shlex.split(line)
        if '-c' in row and '-o' in row: recipes[row[row.index('-o')+1]]=row
    ends=shlex.split(lines[-1]);assert ends[:2]==[':','&&'] and ends[-2:]==['&&',':']
    links[target]=ends[2:-2]
dependents=set()
plan=read(stage/'direct-plan.json')
assert not plan['rebuild_direct']
external={v for v in dependents if not v.startswith(server_prefix)}
assert not external and not plan['reuse_direct'], external
save(stage/'external.json',sorted(external))
extra=stage.parent/'serve-sip-recovery-20261214'/'retained'
expected={v:pin for v,pin in (known['retained']|plan['reuse_direct']).items() if v not in external}
direct=stage.parent/'serve-isolated-worker-memory-20261214'
mapping={v:next(p/v for p in (base,extra,direct,stage.parent/'serve-optional-high-20261214',previous,stage.parent/'serve-response-job-memory-20261215',stage.parent/'serve-responses-parse-memory-20261215')
                if (p/v).is_file() and sha(p/v)==expected[v]) for v in expected}
assert all(sha(f)==expected[v] for v,f in mapping.items())
retained=set(mapping)
assert retained|external=={v for cmd in links.values() for v in cmd if v in manifest['files'] and v!=lib.name}
assert sha(lib)==read(stage/'native.json')['lib']
server_prefix='CMakeFiles/q4t_server.dir/'
def unit(stem):
    dest=stage/(stem+'.o')
    src=(docs/stage.name if stem=='driver' else root/'tests' if stem.startswith('server_') else root/'src/server')/(stem+'.cpp')
    if dest.exists() and dest.stat().st_mtime > src.stat().st_mtime: return dest
    args=[];skip=False
    for arg in recipes[server_prefix+'src/server/chat_http.cpp.o']:
        if skip:skip=False;continue
        if arg in ('-c','-o','-MF','-MT'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        args.append(arg)
    run([args[0],'-I'+str(gen),'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror',
         '-UQ4T_ENABLE_XGRAMMAR',*(['-DQ4T_GRAMMAR_PROCESS_TESTS'] if stem in {'probe','server_application_payload_test','server_object_store_test','server_grammar_process_test','server_conversation_state_test','server_conversation_api_test','grammar_process','object_store','object_worker'} else []),'-I'+str(root/'tests'),'-c',src,'-o',dest])
    return dest
with ThreadPoolExecutor(max_workers=4) as pool:
    objects=list(pool.map(unit, ['driver','server_application_payload_test','server_object_store_test','server_grammar_process_test','server_conversation_api_test','server_conversation_state_test','object_store','object_worker','grammar_process']))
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
