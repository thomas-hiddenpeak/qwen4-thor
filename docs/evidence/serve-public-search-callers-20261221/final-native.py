from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib,json,os,subprocess,re,shlex,shutil
w=Path(__file__).resolve().parent
root=w.parents[1]
stage='serve-combined-delivery-20261217'
native=root/'build'/stage/'primary/source/build/production'
e=root/'docs/evidence'/stage
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(args):subprocess.run(args,cwd=native,check=True)
def capture(args):return subprocess.check_output(args,cwd=native,text=True)
def save(p,obj):p.write_text(json.dumps(obj,indent=2)+'\n')
os.environ['TMPDIR']=str(w)
original=native

prior=root/'.q4t-work'/'serve-native-computer-20261221'
pkg=read(prior/'native.json')
server=prior/'libq4t_server.a'
assert sha(server)==pkg['server'] and sha(prior/'q4t')==pkg['engine']
prior_keys=prior/'identity/generated/q4t/server/chat_protocol_sources.json'
assert sha(prior_keys)==pkg['source_manifest']
overlay=w/'overlay';overlay.mkdir(exist_ok=True)
for folder in ('cmake','src','include','third_party','dataflow-engine','tools'):
    if not (overlay/folder).exists() and (root/folder).is_dir():(overlay/folder).symlink_to(root/folder)
(overlay/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 4.0)\nproject(ProgramFiles LANGUAGES NONE)\ninclude(cmake/ChatProtocolIdentity.cmake)\n')
run(['cmake','-S',overlay,'-B',w/'identity'])
gen=w/'identity/generated'
identity=gen/'q4t/server/chat_protocol_sources.json'
current=read(identity)
before=read(prior_keys)
assert set(current) == set(before)
assert {k:sha(root/k) for k in current}==current
changed={k:[before.get(k),current[k]] for k in current if before.get(k)!=current[k]}
print('changed',list(changed),flush=True)
protocol=re.search('kProtocol.*?"([a-f0-9]{64})"',(identity.parent/'chat_protocol_identity.h').read_text())[1]
assert protocol!=pkg['protocol']
commands=capture(['ninja','-t','commands','q4t']).splitlines()
recipes={}
for line in commands:
    if ' -c ' not in line:continue
    args=shlex.split(line)
    if '-c' in args and '-o' in args:recipes[args[args.index('-o')+1]]=args
link=shlex.split(commands[-1])[2:-2]
pins={n:sha(native/n) for n in link if n.endswith(('.a','.o'))}
direct='CMakeFiles/q4t.dir/src/main.cpp.o'
assert sha(prior/direct)==pkg['objects'][direct]
assert pins.keys()==pkg['retained'].keys()
assert all(v==pkg['retained'][key] for key,v in pins.items() if key!=direct and key not in pkg['libraries'])
for k,v in pkg['libraries'].items():
    assert sha(prior/k)==v==pkg['retained'][k]
    pins[k]=v
def verify():
    for arg in link:
        if arg.endswith(('.a','.o')) and arg!=direct and arg not in pkg['libraries']:
            assert sha(native/arg)==pins[arg],arg
verify()
targets={root/p for p in changed if p.endswith('.h')}
targets.add(gen/'q4t/server/chat_protocol_identity.h')
cache={}
def edges(p):
    if p not in cache:
        pending=set()
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"',p.read_text(errors='ignore'),re.M):
            for base in (p.parent,gen,root/'include',root/'src',root):
                q=(base/name).resolve()
                if not q.is_relative_to(root) or q.is_relative_to(root/'reference'):continue
                if q.is_file():
                    pending.add(q)
                    break
        cache[p]=frozenset(pending)
    return cache[p]
def affected(p):
    seen=set();stack=[p]
    while stack:
        v=stack.pop()
        if v in targets:return True
        if v in seen:continue
        seen.add(v);stack.extend(edges(v))
    return False
dependent=set()
for obj in recipes:
    if '.dir/src/' not in obj or not obj.endswith('.o'):continue
    name=obj.split('.dir/',1)[1][:-2]
    file=root/name
    if not file.is_file():continue
    if affected(file) or name in changed:dependent.add(obj)
    dep=prior/(obj+'.d')
    if dep.exists() and re.search(r'q4t/server/chat_protocol_identity\.h\b',dep.read_text()):
        assert obj in dependent,obj
dependent.add(direct)  # Always rebuild the program entry against this source tree.
print('non-server',[o for o in dependent if 'q4t_server.dir/' not in o],flush=True)
groups=['q4t_server']
assert all(obj==direct or any(obj.startswith('CMakeFiles/'+g+'.dir/') for g in groups) for obj in dependent)

allowed={'src/server/responses_input.cpp','src/server/responses_python.cpp','src/server/shell_authority.cpp','include/q4t/server/responses_tool_search.h','src/server/responses_tool_catalog_history.cpp','include/q4t/server/responses_python.h'}
assert set(changed)==allowed, set(changed)^allowed
assert all('CMakeFiles/q4t_server.dir/'+name+'.o' in dependent for name in changed if name.startswith('src/server/') and name.endswith('.cpp'))
print('dependent',len(dependent),flush=True)
def build(obj):
    name=obj.split('.dir/',1)[1][:-2]
    p=root/name
    dest=w/obj
    dest.parent.mkdir(exist_ok=True,parents=True)
    args=[];skip=False
    for arg in recipes[obj]:
        if skip:skip=False;continue
        if arg in ('-MF','-MT','-o','-c'):skip=True;continue
        if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
        args.append(arg)
    key=hashlib.sha256((str(args)+sha(p)+str({k:v for k,v in changed.items() if k.endswith('.h')})+protocol).encode()).hexdigest()
    stamp=dest.with_suffix('.stamp')
    if not stamp.is_file() or not dest.is_file() or stamp.read_text()!=key+sha(dest):
        assert not dest.exists() or dest.stat().st_nlink==1
        run([args[0],'-I'+str(gen),'-I'+str(root/'include'),*args[1:],*(['-Xcompiler','-Werror'] if name.endswith('.cu') else ['-Wall','-Wextra','-Werror']),'-MMD','-MF',w/(obj+'.d'),'-c',p,'-o',dest])
        stamp.write_text(key+sha(dest))
        print('built',name,flush=True)
    return dest
with ThreadPoolExecutor(6) as pool:
    objects=list(pool.map(build,sorted(dependent,key=lambda o:(o.split('.dir/')[1][:-2] not in changed,o))))

libs=dict(pkg['libraries'])
for k in libs:
    if k!='libq4t_server.a':shutil.copyfile(prior/k,w/k)
for group in groups:
    name='lib'+group+'.a'
    archive=server if name=='libq4t_server.a' else native/name
    assert sha(archive)==pins[name]
    units=[p for p in objects if group+'.dir' in p.parts]
    assert units
    members=capture(['ar','t',archive]).splitlines()
    assert all(members.count(p.name)==1 for p in units) and len({p.name for p in units})==len(units)
    lib=w/name
    shutil.copyfile(archive,lib)
    run(['ar','rcsD',lib,*units])
    for unit in units:
        assert hashlib.sha256(subprocess.check_output(['ar','p',lib,unit.name])).hexdigest()==sha(unit)
    libs[name]=sha(lib)
args=[]
for arg in link:
    if arg.startswith('-Wl,--dependency-file='):continue
    args.append(w/arg if arg==direct or arg=='q4t' or arg in libs else arg)
run(args)
verify()
assert {k:sha(root/k) for k in current}==current
save(w/'native.json',dict(prior=pkg['engine'],prior_protocol=pkg['protocol'],prior_server=sha(server),engine=sha(w/'q4t'),server=libs['libq4t_server.a'],libraries=libs,protocol=protocol,source_manifest=sha(identity),sources=len(current),changed=changed,objects={k:sha(w/k) for k in sorted(dependent)},retained=pins|{direct:sha(w/direct)}|libs))
print('ready',sha(w/'q4t'),flush=True)
