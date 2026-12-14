"""Build the gateway only using the same object recipe as the validated engine."""
from pathlib import Path
import subprocess, json, shlex, hashlib

stage=Path(__file__).resolve().parent
repo=stage.parents[1]
base=stage.parent/'serve-http-pressure-20261214'
native=stage.parent/'serve-observer-mov-release-20261213/primary/source/build/production'
before=json.loads((base/'native.json').read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(*args):
    subprocess.run(args,cwd=native,check=True)
def write(name,value):
    (stage/name).write_text(json.dumps(value,indent=2)+'\n')
for name in ('libq4t_server.a','q4t','identity','q4t-live-webrtc','q4t-live-sip','q4t-sip-media','hosted-shell','q4t-regex'):
    if not (stage/name).exists():(stage/name).symlink_to(base/name)
assert sha(base/'q4t-ingress')==before['ingress']
source='src/service/ingress_main.cpp'
obj='CMakeFiles/q4t_ingress.dir/'+source+'.o'
cmds=subprocess.check_output(['ninja','-t','commands','q4t_ingress'],cwd=native,text=True).splitlines()
row,=[shlex.split(line) for line in cmds if ' -c ' in line and ' -o '+obj+' ' in line]
args=[];skip=False
for arg in row:
    if skip:skip=False;continue
    if arg in ('-c','-o','-MF','-MT'):skip=True;continue
    if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    args.append(arg)
dst=stage/obj
dst.parent.mkdir(exist_ok=True,parents=True)
run(args[0],'-I'+str(repo/'include'),'-I'+str(stage/'identity/generated'),*args[1:],
    '-Wall','-Wextra','-Werror','-c',repo/source,'-o',dst)
print('compiled',obj)
locations=[stage.parent/p for p in ('serve-chat-audio-cache-20261214/retained',
    'serve-sip-recovery-20261214/retained','serve-isolated-worker-memory-20261214',
    'serve-optional-high-20261214','serve-http-pressure-20261214')]
keep=before['retained'].copy()
previous=keep.pop(obj)
assert any((sub/obj).is_file() and sha(sub/obj)==previous for sub in locations)
link=shlex.split(cmds[-1])
assert link[:2]==[':','&&'] and link[-2:]==['&&',':']
inputs={}
out=[]
for token in link[2:-2]:
    if token.startswith('-Wl,--dependency-file='):continue
    if token=='q4t-ingress':token=stage/token
    elif token==obj:token=dst
    elif token in keep:
        inputs[token]=next(sub/token for sub in locations if (sub/token).is_file() and sha(sub/token)==keep[token])
        token=inputs[token]
    else:
        assert not token.startswith('CMakeFiles/') and not token.startswith('libq4t_')
    out.append(token)
assert len([k for k in inputs if k.endswith('.o')])==sum(k.startswith('CMakeFiles/q4t_ingress.dir/') for k in keep)
run(*out)
assert all(sha(v)==keep[k] for k,v in inputs.items())
after=sha(stage/'q4t-ingress')
assert after!=before['ingress']
assert sha(stage/'q4t')==before['candidate_engine']
write('ingress.json',dict(before,prior=before['candidate_engine'],previous_archive=before['lib'],
    prior_protocol=before['candidate_protocol'],candidate_path=str((stage/'q4t').relative_to(repo)),
    ingress=after,prior_ingress=before['ingress'],changed={},retained=keep,
    gateway_source={source:sha(repo/source)},recompiled=[obj]))
write('intermediates.json',{obj:sha(dst),'q4t-ingress':after,'q4t':before['candidate_engine'],
                             'libq4t_server.a':before['lib']})
print('reused',len(inputs),'gateway link inputs, new ingress',after)
