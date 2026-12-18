from pathlib import Path
import hashlib, json, os, shlex, subprocess
w=Path(__file__).resolve().parent
root=w.parents[1]
e=root/'docs/evidence'/w.name
old=w.parent/'serve-audio-source-routing-20261218'
native=w.parent/'serve-combined-delivery-20261217/primary/source/build/production'
digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
prior=json.loads((root/'docs/evidence'/old.name/'after-link.json').read_bytes())
gen=old/'identity/generated'
sources=gen/'q4t/server/chat_protocol_sources.json'
assert digest(sources)==prior['manifest']
assert all(digest(root/k)==v for k,v in json.loads(sources.read_bytes()).items())
lib=w/'libq4t_server.a'
if not lib.exists():
    subprocess.run(['zstd','-qd',old/'libq4t_server.a.zst','-o',lib],check=True)
assert digest(lib)==prior['linked']['libq4t_server.a']
commands=subprocess.check_output(['ninja','-t','commands','q4t_contract_probe'],cwd=native,text=True).splitlines()
recipe=shlex.split(next(c for c in commands if ' -c ' in c and c.endswith('contract_probe.cpp')))
args=['/usr/bin/g++-14','-I'+str(gen),'-I'+str(root),'-I'+str(root/'include')]
skip=False
for a in recipe[1:-1]:
    if skip:skip=False;continue
    if a in ('-MF','-MT','-o','-c'):skip=True;continue
    if a in ('-MD','-fmodules-ts') or a.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):continue
    args.append(a)
args+=['-Wall','-Wextra','-Werror']
os.environ['TMPDIR']=str(w)
subprocess.run(args+['-c',e/'probe.cpp','-o',w/'probe.o'],cwd=native,check=True)
args=[]
libs={}
for item in shlex.split(commands[-1])[2:-2]:
    if item.startswith('-Wl,--dependency-file='):continue
    if item.endswith('contract_probe.cpp.o'):item=w/'probe.o'
    elif item=='q4t_contract_probe':item=w/'probe'
    elif item.endswith('.a'):
        name=lib if item=='libq4t_server.a' else native/item
        libs[item]=digest(name)
        item=name
    args.append(item)
assert libs==prior['linked']
subprocess.run(args,cwd=native,check=True)
(e/'probe.json').write_text(json.dumps(dict(manifest=digest(sources),source=digest(e/'probe.cpp'),libraries=libs,binary=digest(w/'probe')),indent=2)+'\n')
print('probe',digest(w/'probe'))
