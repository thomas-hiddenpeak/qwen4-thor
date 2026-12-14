"""Recompile native dependents of SIP owner recovery and the protocol ID."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, json, re, shlex, shutil, subprocess, sys

stage=Path(__file__).resolve().parent
root=stage.parents[1]
previous=stage.parent/'serve-memory-observation-20261214'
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
known=read(docs/'serve-memory-observation-20261214/native.json')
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
assert sorted(changed)==[
    'src/server/chat_http.cpp','src/server/sip_child.cpp','src/server/sip_child.h',
    'src/server/sip_outbound_call.cpp','src/server/sip_service.cpp'] and all(sha(root/k)==v for k,v in current.items())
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
for line in output(['ninja','-t','deps']).splitlines():
    if line and not line.startswith(' '):obj=line.split(':',1)[0]
    elif line.strip().endswith(('/q4t/server/chat_protocol_identity.h',
                                '/src/server/sip_child.h','/src/server/sip_outbound_call.h')):
        dependents.add(obj)
server_prefix='CMakeFiles/q4t_server.dir/'
dependents.update(server_prefix+k+'.o' for k in changed if k.endswith('.cpp'))
for f in (root/'src/server').glob('*.cpp'):
    if any(('#include "'+name+'"') in f.read_text() for name in (
            'q4t/server/chat_protocol_identity.h','sip_child.h','sip_outbound_call.h')):
        dependents.add(server_prefix+str(f.relative_to(root))+'.o')
assert all(k in recipes for k in dependents)
assert len(dependents)==12, sorted(dependents)
# An updated libq4t_server.a does not contain the separately linked main
# and ingress objects. Never fall back to a pre-layout object from the seed.
outside={v for v in known['recompiled'] if not v.startswith(server_prefix)}
assert len(outside)==6 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in outside
assert outside <= {v for cmd in links.values() for v in cmd}
dependents.update(outside)
prior=read(docs/'serve-memory-observation-20261214/preview.json')
assert prior['bindings']['candidate']['primary']['protocol_sha256']==known['candidate_protocol']
retained={v for cmd in links.values() for v in cmd if v in manifest['files'] and
          v not in dependents and v!=lib.name}
saved=earlier/'retained-objects/serve-observer-mov-release-20261213-primary'
extra=stage/'retained';extra.mkdir(exist_ok=True)
mapping={v:base/v if (base/v).is_file() else extra/v for v in sorted(retained)}
absent=[v for v,f in mapping.items() if not f.is_file()]
if absent:run(['tar','--zstd','-xf',saved/'objects.tar.zst','-C',extra,'--',*absent])
assert all(sha(f)==manifest['files'][v]['sha256'] for v,f in mapping.items())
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
print('rebuilding',len(dependents),flush=True)
with ThreadPoolExecutor(max_workers=7) as pool:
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
        elif part in retained:part=mapping[part]
        args.append(part)
    run(args)
assert sha(stage/'q4t-ingress')==known['ingress']
assert all(sha(f)==known['retained'][v] for v,f in mapping.items())
assert set(mapping)==set(known['retained'])
for sub in ('hosted-shell','q4t-regex'):
    if not (stage/sub).exists() and (native/sub).is_dir():(stage/sub).symlink_to(native/sub)
issued=read(docs/'serve-inference-contract-release-20261214/issued.json')
save(stage/'native.json',dict(candidate_protocol=protocol,candidate_engine=sha(stage/'q4t'),
     candidate_path=str((stage/'q4t').relative_to(root)),ingress=sha(stage/'q4t-ingress'),
     registered_782=issued['publication']['engine'],prior=known['candidate_engine'],
     prior_protocol=known['candidate_protocol'],changed=changed,native_inputs=len(current),
     recompiled=sorted(dependents),lib=sha(lib),previous_archive=sha(original),
     candidate_sources_sha256=sha(gen/'q4t/server/chat_protocol_sources.json'),
     retained={v:sha(f) for v,f in mapping.items()}))
print('built',sha(stage/'q4t'))
