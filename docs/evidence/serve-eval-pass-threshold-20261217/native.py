from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib,json,os,subprocess,re,shlex,shutil
w=Path(__file__).resolve().parent
root=w.parents[1]
stage='serve-storage-guard-release-20261216'
native=w.parent/stage/'primary/source/build/production'
e=root/'docs/evidence'/stage
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(args):subprocess.run(args,cwd=native,check=True)
def capture(args):return subprocess.check_output(args,cwd=native,text=True)
def save(p,obj):p.write_text(json.dumps(obj,indent=2)+'\n')
os.environ['TMPDIR']=str(w)
original=w.parent/'serve-dense-json-admission-20261217'
prior=w.parent/'serve-dense-object-reply-20261217'
e=root/'docs/evidence'/prior.name
pkg=read(e/'native.json')
server=prior/'libq4t_server.a'
assert sha(prior/'q4t')==pkg['engine'] and sha(server)==pkg['server']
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
assert current.keys()==before.keys() and len(current)==1156
assert {k:sha(root/k) for k in current}==current
changed={k:[before[k],current[k]] for k in current if before[k]!=current[k]}
assert set(changed)==set(['src/server/eval_execution.cpp', 'src/server/eval_grading.cpp', 'src/server/eval_grading.h', 'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h', 'src/server/eval_similarity.cpp']), changed.keys()
protocol=re.search('kProtocol.*?"([a-f0-9]{64})"',(identity.parent/'chat_protocol_identity.h').read_text())[1]
assert protocol!=pkg['protocol']
commands=capture(['ninja','-t','commands','q4t']).splitlines()
recipes={}
for line in commands:
    if ' -c ' not in line:continue
    args=shlex.split(line)
    if '-c' in args and '-o' in args:recipes[args[args.index('-o')+1]]=args
new='CMakeFiles/q4t_server.dir/src/server/stored_write.cpp.o'
assert new not in recipes and (root/'CMakeLists.txt').read_text().count('  src/server/stored_write.cpp\n')==1
recipes[new]=[x.replace('conversation_state.cpp','stored_write.cpp') for x in recipes[new.replace('stored_write','conversation_state')]]
link=shlex.split(commands[-1])[2:-2]
pins=pkg['retained']
direct='CMakeFiles/q4t.dir/src/main.cpp.o'
assert sha(original/direct)==pins[direct]
def verify():
    for arg in link:
        if arg.endswith(('.a','.o')) and arg not in ('libq4t_server.a',direct):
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
assert all(obj.startswith('CMakeFiles/q4t_server.dir/') for obj in dependent)
assert all(('CMakeFiles/q4t_server.dir/'+name+'.o') in dependent for name in changed if name.endswith('.cpp'))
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
    key=hashlib.sha256((str(args)+protocol+sha(p)).encode()).hexdigest()
    stamp=dest.with_suffix('.stamp')
    if not stamp.is_file() or not dest.is_file() or stamp.read_text()!=key+sha(dest):
        assert not dest.exists() or dest.stat().st_nlink==1
        run([args[0],'-I'+str(gen),'-I'+str(root/'include'),*args[1:],'-Wall','-Wextra','-Werror','-MMD','-MF',w/(obj+'.d'),'-c',p,'-o',dest])
        stamp.write_text(key+sha(dest))
        print('built',name,flush=True)
    return dest
with ThreadPoolExecutor(6) as pool:
    units=list(pool.map(build,sorted(dependent)))
members=capture(['ar','t',server]).splitlines()
assert all(members.count(p.name)==1 for p in units) and len({p.name for p in units})==len(units)
lib=w/'libq4t_server.a'
shutil.copyfile(server,lib)
run(['ar','rcsD',lib,*units])
args=[]
for arg in link:
    if arg.startswith('-Wl,--dependency-file='):continue
    args.append(original/arg if arg==direct else w/arg if arg in {'q4t',lib.name} else arg)
run(args)
verify()
assert {k:sha(root/k) for k in current}==current
save(w/'native.json',dict(prior=pkg['engine'],prior_protocol=pkg['protocol'],prior_server=sha(server),engine=sha(w/'q4t'),server=sha(lib),protocol=protocol,source_manifest=sha(identity),sources=len(current),changed=changed,objects={k:sha(w/k) for k in sorted(dependent)},retained=pins|{direct:sha(original/direct)}))
print('ready',sha(w/'q4t'),flush=True)
