"""Verify inherited resource limits and actual child process controls on Thor."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-isolated-worker-memory-20261214'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


old, new = read(parent / 'native.json'), read('native.json')
direct = read('external.json')
assert check(old, new, read(parent / 'intermediates.json')) == direct
hits={k:v for k,v in new['retained'].items() if k not in old['retained']}
assert len(hits)==8 and not direct and old['ingress']==new['ingress']
for name, verified in [('direct-plan.json',False), ('verified.json',True)]:
    assert read(name)==dict(rebuild_direct=[],reuse_direct=hits,files_verified=verified)
assert direct == [o for o in new['recompiled'] if not o.startswith('CMakeFiles/q4t_server.dir/')]
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert len(delta) == 14
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
affected = {k:v for k,v in delta.items() if k in semantics}
assert len(affected) == 1 and read('semantics.json') == affected
assert all(semantics[k] == sources[k] for k in affected)
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
log = (d / 'build.log').read_text()
compiled = sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))
assert 'warning:' not in log and 'error:' not in log
assert len(compiled) == 20 and compiled == new['recompiled'] and set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 81 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert '26 tests, 26 passed, 0 failed, 0 skipped' in (d / 'unit.log').read_text()
assert 'Ran 2 tests' in (d/'test.log').read_text() and (d/'test.log').read_text().strip().endswith('OK')
assert pins['before-grammar.cpp'] == previous['src/server/grammar_process.cpp']
assert all('CMakeFiles/q4t_server.dir/'+path+'.o' in compiled for path in delta if path.endswith('.cpp'))
assert len([k for k in delta if k.endswith('.cpp')])==13
header='include/q4t/server/grammar_process.h'
text=(root/header).read_text()
start=text.index('// Tighten both inherited limits')
end=text.index('// Shared child entry validation:',start)
assert hashlib.sha256((text[:start]+text[end:]).encode()).hexdigest()==previous[header]
assert (d/'before.log').read_text().splitlines()==[
    'soft ready 134217728/134217728 8388608/8388608 32/32 0/0',
    'hard refused 50331648/100663296 4194304/16777216 20/64 0/0',
    'ceiling ready 134217728/134217728 8388608/8388608 32/32 0/0',
    'oversized ready 134217728/134217728 8388608/8388608 32/32 0/0']
tail=' 4194304/8388608 20/32 0/0'
assert (d/'after.log').read_text().splitlines()==[
    'soft ready 67108864/134217728'+tail,
    'hard ready 50331648/100663296'+tail,
    'ceiling ready 134217728/134217728'+tail,
    'oversized refused 67108864/134217728'+tail]
host = read('host.json')
assert host['arch']=='aarch64' and 'Thor' in host['model'] and host['model_starts']==0
assert hashlib.sha256((d/'children.json').read_bytes()).hexdigest()==host['children_sha256']
claims=read('children.json')
assert claims['engine']==new['candidate_engine'] and claims['owner_unchanged']
mib=1024**2
assert claims['settings']==dict(AS=[1536*mib,3072*mib],STACK=[4*mib,16*mib],NOFILE=[24,64],CPU=[1,300])
expected={'asr-statistics':2,'file-audio':30,'file-document':120,'file-fetch':35,
          'file-legacy':120,'file-pdf':120,'file-video':30,'file-webp':30,'mcp':35,
          'speech-codec-stream':30,'speech-encode':30,'web-page':35}
assert len(claims['workers'])==len({w['pid'] for w in claims['workers']})==12
assert {w['name'] for w in claims['workers']}==expected.keys()
for worker in claims['workers']:
    assert worker['engine'] and worker['exit'] in (2,3)
    assert worker['actual']==dict(AS=[1536*mib,2048*mib],STACK=[4*mib,8*mib],
        NOFILE=[24,32],CORE=[0,0],CPU=[1,expected[worker['name']]])
print('Verified original failures, stricter limits, 12 CPU worker entries and process cleanup.')
