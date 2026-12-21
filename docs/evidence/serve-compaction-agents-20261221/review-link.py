from pathlib import Path
import json,os,shlex,subprocess,hashlib,sys,concurrent.futures
w=Path(__file__).resolve().parent
root=w.parents[1]
mode=sys.argv[1]
assert mode in ('units','before','after','first','host','original')
native=root/'build'/'serve-combined-delivery-20261217/primary/source/build/production'
previous=native.parents[2]/'linked/build.json'
read=lambda p:json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
os.environ['TMPDIR']=str(w)

prior=root/'.q4t-work'/'serve-public-search-callers-20261221'
updated=read(w/'native.json') if (w/'native.json').exists() else read(prior/'native.json')
old=read(prior/'native.json')
legacy=mode in ('before','first','original')
out=prior if legacy else w
gen=out/'identity/generated'
source=gen/'q4t/server/chat_protocol_sources.json'
identity=old if legacy else updated
assert sha(source)==identity['source_manifest']
for k,v in read(source).items():
    if not legacy or not (w/'native.json').exists() or k not in updated.get('changed',{}):assert sha(root/k)==v,k
libs=read(previous)['libraries']
libs['libq4t_server.a']=identity['server']
libs.update(identity['libraries'])
assert sha(out/'libq4t_server.a')==identity['server']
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


tests=[w/'entry.cpp',root/'src/server/object_store.cpp',root/'src/server/object_worker.cpp',root/'src/server/native_crypto.cpp',root/'src/server/file_webp.cpp',root/'src/server/file_document_worker.cpp',root/'src/server/file_video.cpp']
tests += [root/'tests'/('server_'+n+'_test.cpp') for n in ("responses_compaction","responses_context","responses_input","responses_item_shape","responses_output","responses_execution")]
def compile(p):
    dest=w/(mode+'-'+p.name+'.o')
    cmd=args+(['-DQ4T_GRAMMAR_PROCESS_TESTS=1'] if mode=='units' else [])
    if p.name=='native_crypto.cpp':
        line=next(c for c in commands if ' -c ' in c and c.endswith('/native_crypto.cpp'))
        options=shlex.split(line)
        cmd=cmd+[x for x in options if x.startswith('-DQ4T_SYSTEM_CRYPTO_LIBRARY=')]
        for k,x in enumerate(options):
            if x=='-isystem':cmd.extend(options[k:k+2])
    key=hashlib.sha256((sha(source)+sha(p)+str(cmd)).encode()).hexdigest()
    stamp=dest.with_suffix('.stamp')
    if not dest.exists() or not stamp.exists() or stamp.read_text()!=key+sha(dest):
        subprocess.run([*cmd,'-c',p,'-o',dest],cwd=native,check=True)
        stamp.write_text(key+sha(dest))
    return dest
paths=tests if mode in ('units','first') else [w/'probe.cpp']
if mode in ('host','original'):paths=[root/'tests/files_api_fixture.cpp',root/'docs/evidence/serve-file-recovery-20261217/host.cpp']
with concurrent.futures.ThreadPoolExecutor(5) as pool: objs=list(pool.map(compile,paths))
target=w/mode
link=[]
pins={}
for arg in shlex.split(commands[-1])[2:-2]:
    if arg.startswith('-Wl,--dependency-file='):continue
    if arg.endswith('contract_probe.cpp.o'):link.extend(objs);continue
    if arg=='q4t_contract_probe':arg=target
    elif arg=='libq4t_server.a' or arg in identity['libraries']:
        pins[arg]=sha(out/arg)
        arg=out/arg
    elif arg.endswith('.a'):pins[arg]=sha(native/arg)
    link.append(arg)
assert pins==libs
subprocess.run(link,cwd=native,check=True)
(w/(mode+'-link.json')).write_text(json.dumps(dict(manifest=sha(source),engine=identity['engine'],linked=libs,
    inputs={str(p.relative_to(root)) if p.parent!=w else p.name:sha(p) for p in paths},binary=sha(target)),indent=2)+'\n')
print(mode,sha(target))
