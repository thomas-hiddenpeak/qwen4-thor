"""Review native inputs, isolated wait tests and real call records offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-sip-recovery-20261214'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


old, new = read(parent / 'native.json'), read('native.json')
assert check(old, new, read(parent / 'intermediates.json')) == []
hits = {k: v for k, v in new['retained'].items() if k not in old['retained']}
assert len(hits) == 6
for key, verified in [('direct-plan.json', False), ('verified.json', True)]:
    assert read(key) == dict(rebuild_direct=[], reuse_direct=hits, files_verified=verified)
assert new['ingress'] == old['ingress']
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert set(delta) == {'src/server/chat_http.cpp', 'src/server/live_media_process.cpp',
                      'include/q4t/server/live_media_process.h'}
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
http = 'src/server/chat_http.cpp'
assert read('semantics.json') == {http: delta[http]}
assert read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256'][http] == sources[http]
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
log = (d / 'build.log').read_text()
compiled = sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))
assert 'warning:' not in log and 'error:' not in log
assert len(compiled) == 11 and compiled == new['recompiled'] and set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 64 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6

before, after = read('before.json'), read('after.json')
assert before.keys() == after.keys() == {'idle','reuse','echild'}
assert {k:v['code'] for k,v in before.items()} == {'idle':14, 'reuse':17, 'echild':19}
assert all(v == dict(code=0, extra=0, stdout='retired, unrelated status intact, four slots usable')
           for v in after.values())
assert (d / 'loop.log').read_text().splitlines() == [
    'loopback call, two active workers, DTMF delivered, deferred=1',
    'loopback call, two active workers, DTMF delivered, deferred=0', 'all media workers reaped']
assert 'Ran 4 tests' in (d / 'environment.log').read_text()
assert (d / 'environment.log').read_text().strip().endswith('OK')
lease, result, business = read('lease.json'), read('result.json'), read('business.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 400
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 38
assert all(r['status'] == 'OK' for r in samples)
assert {p for r in samples for p in r['pids']} == {result['pid']}
assert result['status'] == 'PASS' and result['starts'] == 1
assert result['engine'] == new['candidate_engine'] and result['ingress'] == new['ingress']
assert result['protocol'] == new['candidate_protocol']
assert result['worker_sha256'] == read(d.parent / 'serve-live-address-space-20261214/candidate.json')['binaries']
assert result['registered_revision'] == 782 and result['registered_engine'] == new['registered_782']
assert result['ports_free'] and result['protected_unchanged'] and len(result['protected']) == 13
assert result['model_exit'] == 0 and result['business'] == business
assert business['model_pid'] == result['pid'] and business['ingress_pid'] > 0
calls = business['calls']
assert len(calls) == len({(c['pid'],c['start']) for c in calls}) == 5
assert all(c['create'] == 201 and c['hangup'] == c['http_ready'] == 200 and c['released'] for c in calls)
assert '17 + 25' in read('chat.json')['messages'][0]['content']
choice = read('chat.wire')['choices'][0]
assert choice['message']['content'].strip() == '42' and choice['finish_reason'] == 'stop'
assert business['chat'] == dict(answer='42',status=200)
print('Verified media retirement, two encrypted loopbacks, five WebRTC releases and TLS Chat.')
