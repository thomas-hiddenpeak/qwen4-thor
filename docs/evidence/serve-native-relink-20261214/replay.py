"""Replay only the final two Ninja link rules against individually checked files."""
from pathlib import Path
import json,shlex,subprocess,sys,shutil,os
stage=Path(__file__).resolve().parent
root=stage.parents[1]
sys.path.insert(0,str(root))
from tools.ci.native_relink import check, file_digest, link_inputs, reusable
def read(p): return json.loads(p.read_bytes())
def write(p,v): p.write_text(json.dumps(v,indent=2)+'\n')
repo=root/'docs/evidence/serve-memory-observation-20261214'
old=stage.parent/'serve-observer-mov-release-20261213/primary/source/build/production'
source=stage.parent/'serve-sip-recovery-20261214'
cache=stage.parent/'serve-chat-audio-cache-20261214/retained'
prior,pins=read(repo/'native.json'),read(repo/'intermediates.json')
bad=read(source/'first/native.json')
before=read(source/'native.json')
expected=link_inputs(prior)
actual=read(source/'verify-intermediate.json')
assert len(expected)==6
def retained(name):return cache/name if (cache/name).is_file() else source/'retained'/name
baseline=stage/'seed'; checked=stage/'checked'
for d in (baseline,checked):
    d.mkdir(exist_ok=False)
for k in sorted(expected):
    (baseline/k).parent.mkdir(exist_ok=True,parents=True)
    assert file_digest(retained(k))==bad['retained'][k]
    shutil.copyfile(retained(k),baseline/k)
hits=reusable(prior,pins,baseline)
assert len(hits)==3
try: check(prior,bad,hits)
except ValueError as ex:
    assert all(k in str(ex) for k in expected-hits.keys())
    print('rejected',ex)
else: raise AssertionError()
for k in sorted(expected):
    original=baseline/k if k in hits else source/k
    assert file_digest(original)==pins[k]==actual[k]
    (checked/k).parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(original,checked/k)
pool=reusable(prior,pins,checked)
assert len(pool)==6
artifacts={k:retained(k) for k in before['retained']}
assert all(file_digest(p)==before['retained'][k] for k,p in artifacts.items())
for k in expected:artifacts[k]=checked/k
lib=source/'libq4t_server.a'
assert file_digest(lib)==before['lib']
artifacts[lib.name]=lib
used=set()
for target,name,field in [('q4t_ingress','q4t-ingress','ingress'),('q4t','q4t','candidate_engine')]:
    line=subprocess.check_output(['ninja','-t','commands',target],cwd=old,text=True).splitlines()[-1]
    row=shlex.split(line)
    assert row[:2]==[':','&&'] and row[-2:]==['&&',':']
    command=[]
    for v in row[2:-2]:
        if v.startswith('-Wl,--dependency-file='):continue
        if v in artifacts:
            used.add(v)
            v=artifacts[v]
        elif v==name:v=stage/name
        elif v.endswith('.o'):raise AssertionError(v)
        command.append(v)
    assert not (stage/name).exists() and '-o' in command and command[command.index('-o')+1]==stage/name
    subprocess.run(command,cwd=old,check=True)
    assert file_digest(stage/name)==before[field]
    print('identical',name,before[field])
assert set(artifacts)==used
for f in ('libq4t_server.a','identity/generated/q4t/server/chat_protocol_sources.json'):
    dest=stage/f
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.symlink_to(source/f)
candidate={**before,'candidate_path':str((stage/'q4t').relative_to(root)),
           'recompiled':sorted(set(before['recompiled'])-expected),
           'retained':dict(before['retained'],**pool)}
assert check(prior,candidate,pool)==[]
write(stage/'native.json',candidate)
write(stage/'comparison.json',{'all_inputs':len(used),'seed_hits':sorted(hits),'replaced':sorted(expected-hits.keys()),'direct':pool,'engine':candidate['candidate_engine'],'ingress':candidate['ingress']})
