"""Link a single direct store fixture against retained libraries from three code versions."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

w = Path(__file__).resolve().parent
root = w.parents[1]
assert w.parent == root/'build'
os.environ['TMPDIR'] = str(w)
stage = 'serve-combined-delivery-20261217'
proof = root/'docs/evidence'/stage
guard = 'serve-chat-history-guard-20261217'
role = sys.argv[1]
assert role in ('primary','fallback','current')
actual = 'primary' if role == 'current' else role
source = w.parent/stage/actual/'source'
prod = source/'build/production'


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def read(p):
    return json.loads(p.read_bytes())


if role == 'current':
    version = w.parent/guard
    gen = version/'identity/generated'
    source = root
    ref = root/'docs/evidence'/guard
    identity = read(ref/'native.json')
    engine = identity['engine']
    libraries = json.load(gzip.open(ref/'unit.json.gz'))['candidate-link']['linked']
    server = w/'libq4t_server.a'
    if not server.exists():
        subprocess.run(['zstd','-qdc',version/'libq4t_server.a.zst'],stdout=server.open('xb'),check=True)
    assert sha(server) == identity['server']
    assert sha(gen/'q4t/server/chat_protocol_sources.json') == identity['source_manifest']
else:
    gen = prod/'generated'
    identity = read(proof/(role+'-linked.json'))
    engine = identity['engine']
    libraries = identity['libraries']
    server = prod/'libq4t_server.a'
    assert engine == read(proof/'registration/packages.json')[role]['binary']
    assert sha(prod/'q4t') == engine
manifest = gen/'q4t/server/chat_protocol_sources.json'
assert all(sha(source/key)==value for key,value in read(manifest).items())
commands = subprocess.check_output(['ninja','-t','commands','q4t_contract_probe'],cwd=prod,text=True).splitlines()
recipe = shlex.split(next(c for c in commands if ' -c ' in c and c.endswith('contract_probe.cpp')))
args = ['/usr/bin/g++-14','-I'+str(gen),'-I'+str(source),'-I'+str(source/'include')]
skip = False
for a in recipe[1:-1]:
    if skip:
        skip = False
        continue
    if a in ('-MF','-MT','-o','-c'):
        skip = True
        continue
    if a in ('-MD','-fmodules-ts') or a.startswith(('-fmodule-mapper=','-fdeps-format=','-fdeps-file=')):
        continue
    args.append(a)
args += ['-Wall','-Wextra','-Werror']
if role == 'current':
    args += ['-DQ4T_HISTORY_BINDING']
obj = w/(role+'.o')
subprocess.run([*args,'-c',w/'probe.cpp','-o',obj],cwd=prod,check=True)
binary = w/role
link, pins = [], {}
for arg in shlex.split(commands[-1])[2:-2]:
    if arg.startswith('-Wl,--dependency-file='):
        continue
    if arg.endswith('contract_probe.cpp.o'):
        link.append(obj)
        continue
    if arg == 'q4t_contract_probe':
        arg = binary
    elif arg == 'libq4t_server.a':
        pins[arg] = sha(server)
        arg = server
    elif arg.endswith('.a'):
        pins[arg] = sha(prod/arg)
    link.append(arg)
assert pins == libraries
subprocess.run(link,cwd=prod,check=True)
row = dict(role=role,engine=engine,source_manifest=sha(manifest),linked=pins,probe=sha(w/'probe.cpp'),
           binary=sha(binary),headers={p:sha(source/'include/q4t/server'/p)
                                      for p in ('chat_storage.h','object_store.h','output_schema.h')})
(w/(role+'-link.json')).write_text(json.dumps(row,indent=2)+'\n')
print(role,engine[:12],sha(binary),len(pins))
