"""Link just the three text planners into a Thor host contract against the verified parent library."""
from pathlib import Path
import hashlib, json, shlex, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

stage = Path(__file__).resolve().parent
repo = stage.parents[1]
parent = stage.parent / 'serve-body-headroom-20261214'
native = stage.parent / 'serve-observer-mov-release-20261213/primary/source/build/production'
mode = sys.argv[1]
assert mode in ('before','after')
def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def commands(*args):
    return subprocess.check_output(args,cwd=native,text=True)
def run(args):
    subprocess.run(args,cwd=native,check=True)
proof=json.loads((repo/'docs/evidence/serve-body-headroom-20261214/native.json').read_bytes())
lib=parent/'libq4t_server.a'
assert sha(lib)==proof['lib']
lines=commands('ninja','-t','commands','q4t').splitlines()
recipe=next(shlex.split(s) for s in lines if ' -c ' in s and 'src/server/responses_plan.cpp.o ' in s)
options=[]
skip=False
for arg in recipe:
    if skip:skip=False;continue
    if arg in ('-c','-o','-MF','-MT'):skip=True;continue
    if arg in ('-MD','-fmodules-ts') or arg.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    options.append(arg)
sources=['tests/test_main.cpp','tests/server_responses_plan_test.cpp']
new=['src/server/'+k+'.cpp' for k in ['input_contract','chat_contract','completion_plan','responses_plan']]
sources.extend(new if mode=='after' else [])
def compile_one(src):
    out=stage/(mode+'-'+Path(src).stem+'.o')
    args=[options[0],'-I'+str(parent/'identity/generated'),'-I'+str(repo/'include'),*options[1:],'-Wall','-Wextra','-Werror']
    if src=='tests/test_main.cpp':
        args.append('-UQ4T_ENABLE_XGRAMMAR')
    run([*args,'-c',repo/src,'-o',out])
    return out
with ThreadPoolExecutor(max_workers=6) as pool:
    objects=list(pool.map(compile_one,sources))
roots=[stage.parent/q for q in ('serve-chat-audio-cache-20261214/retained','serve-sip-recovery-20261214/retained',
    'serve-isolated-worker-memory-20261214','serve-optional-high-20261214','serve-ingress-pressure-20261214')]
args=[]
for part in shlex.split(lines[-1])[2:-2]:
    if part.startswith('-Wl,--dependency-file='):continue
    if part.endswith('/main.cpp.o'):args.extend(objects);continue
    if part.endswith(('/serve_diagnostics.cpp.o','/live_worker_exec.cpp.o')): continue
    if part=='q4t':part=stage/mode
    elif part==lib.name:part=lib
    elif part in proof['retained']:
        part=next(p/part for p in roots if (p/part).is_file() and sha(p/part)==proof['retained'][part])
    args.append(part)
run(args)
result=dict(sources={p:sha(repo/p) for p in sources},linked=sha(lib),binary=sha(stage/mode))
(stage/(mode+'.json')).write_text(json.dumps(result,indent=2)+'\n')
