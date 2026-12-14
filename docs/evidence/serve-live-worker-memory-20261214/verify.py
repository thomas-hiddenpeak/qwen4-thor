"""Verify live worker reservations across two private Thor memory domains offline."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-media-retirement-20261214'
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
assert not hits
for key, verified in [('direct-plan.json', False), ('verified.json', True)]:
    assert read(key) == dict(rebuild_direct=[], reuse_direct=hits, files_verified=verified)
assert new['ingress'] != old['ingress']
direct = read('external.json')
assert len(direct) == 8 and set(direct) == old['retained'].keys() - new['retained'].keys()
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
assert len(affected) == 3 and read('semantics.json') == affected
assert all(semantics[k] == sources[k] for k in affected)
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
log = (d / 'build.log').read_text()
compiled = sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))
assert 'warning:' not in log and 'error:' not in log
startup = 'CMakeFiles/q4t_startup_plan.dir/src/runtime/startup_plan.cpp.o'
assert pins[startup] == pins['parent-startup.o']
assert 'startup plan unchanged ' + pins[startup] in log
compiled.remove(startup)
assert len(compiled) == 361 and compiled == new['recompiled'] and set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 68 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert '43 tests, 43 passed, 0 failed, 0 skipped' in (d / 'unit.log').read_text()
for test in ('workers_share_session_and_optional_model_headroom','worker_and_weight_race_has_one_winner'):
    assert '[PASS] http_live_' + test in (d / 'unit.log').read_text()
for name, count in (('rtp', 9), ('retirement', 6)):
    value = (d / (name+'.log')).read_text()
    assert f'Ran {count} tests' in value and value.strip().endswith('OK')
assert (d / 'limits.log').read_text().count('PASS ') == 6
assert 'warning:' not in (d / 'workers.log').read_text()
assert (d / 'loop.log').read_text().splitlines() == [
    'loopback call, two active workers, DTMF delivered, deferred=1',
    'loopback call, two active workers, DTMF delivered, deferred=0', 'all media workers reaped']
before = read(d.parent / 'serve-live-address-space-20261214/candidate.json')['binaries']
after = read('workers.json')['binaries']
assert before.keys() == after.keys() == {'q4t-live-webrtc','q4t-live-sip','q4t-sip-media'}
assert [k for k in after if before[k] != after[k]] == ['q4t-sip-media']
assert after == {k:pins[k] for k in after}
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 680
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 84
assert all(r['status'] == 'OK' for r in samples)
baseline = d.parent / 'serve-memory-observation-20261214'
reference = read(baseline / 'business.json')['quality']
assert reference['cosine'] >= .999 and reference['maximum'] <= .005
assert reference['dimensions'] == 1024 and abs(reference['norm2']-1) < 2e-6
answer = (baseline / 'answer.wire').read_bytes()
assert answer == (d/'before-pressure.wire').read_bytes() == (d/'after-retry.wire').read_bytes()
pids, domains = set(), set()
mib = 1024**2
listener, media, margin = 1280*mib, 512*mib, 512*mib
for role, build, workers in [('before', old, before), ('after', new, after)]:
    prior = role == 'before'
    def load(name):
        return read(role + '-' + name)
    domain, cleanup = load('domain.json'), load('cleanup.json')
    assert cleanup == dict(domain=domain['domain_id'], removed=True, child=0)
    assert not domain['policy']['physical_ram_limit']
    domains.add(domain['domain_id'])
    result, business = load('result.json'), load('business.json')
    assert result['status'] == business['status'] == 'PASS'
    assert result['starts'] == 1 and result['old'] is prior and business['old'] is prior
    assert result['engine'] == build['candidate_engine'] and result['ingress'] == build['ingress']
    assert result['protocol'] == build['candidate_protocol'] and result['worker_sha256'] == workers
    assert result['registered_revision'] == 782 and result['registered_engine'] == new['registered_782']
    assert result['ports_free'] and result['protected_unchanged'] and len(result['protected']) == 13
    assert result['protected'] == read('before-result.json')['protected']
    assert result['model_exit'] == 0 and result['business'] == business
    assert business['model_pid'] == result['pid'] and business['ingress_pid'] > 0
    pids.add(result['pid'])
    assert '17 + 25' in load('chat.json')['messages'][0]['content']
    choice = load('chat.wire')['choices'][0]
    assert choice['message']['content'].strip() == '42' and choice['finish_reason'] == 'stop'
    assert business['chat'] == dict(answer='42',status=200,tenant='alpha')
    assert business['quality'] == reference and load('embedding.json') == read(baseline/'embedding.json')
    assert business['pressure'] == (200 if prior else 503)
    states = business['embedding_health']
    assert states['initial']['load_attempts'] == 0 and states['final']['state'] == 'ready'
    assert states['final']['load_attempts'] == 2 and states['final']['load_failures'] == int(not prior)
    calls = business['calls']
    assert [r['create'] for r in calls] == ([201,201] if prior else [201,503,201])
    if not prior:
        assert load('limited.wire')['error']['code'] == 'memory_pressure'
        assert load('pressure.wire')['error']['code'] == 'embedding_resource_exhausted'
        assert calls[1]['no_worker'] and business['retry'] == 200
        state = states['pressure']
        assert state['state'] == 'degraded' and not state['core_readiness_dependency']
        assert state['load_attempts'] == state['load_failures'] == 1 and state['device_bytes'] == 0
    first, last = calls[0], calls[-1]
    for call in (first, last):
        assert call['dtls_channel_open'] and call['released'] and call['hangup'] == 200
    assert first['pid'] != last['pid'] and business['no_kernel_pressure']
    obs = {o['label']: o for o in business['observations']}
    labels = ['idle','connected','weights-limit','survived','released','media-limit','media-result',
              'restored'] + ([] if prior else ['readmitted']) + ['complete']
    assert list(obs) == labels and len(labels) == len(business['observations'])
    session = obs['connected']['realtime']
    assert session == 3688*mib
    for key, entry in obs.items():
        assert entry['ready'] == 200 and entry['listener'] == obs['idle']['listener']
        assert entry['sip']['ready'] == 1 and entry['sip']['worker_losses'] == 0
        assert not any(entry['events'].values()) and 'oom_kill' in entry['events']
        active = first if key in ('connected','weights-limit','survived') else (
            last if key == ('media-result' if prior else 'readmitted') else None)
        assert entry['media'] == ({str(active['pid']):active['start']} if active else {})
        assert entry['realtime'] == (session if active else 0)
        assert entry['optional'] == (None if prior else listener + (media+session if active else 0))
    bound = session + margin + 2*1191586416
    assert bound < obs['weights-limit']['headroom'] < bound + listener + media
    bound = session + margin + listener
    assert bound < obs['media-limit']['headroom'] < bound + media
    assert obs['idle']['limit'] == obs['restored']['limit'] == obs['complete']['limit'] == 24576*mib
assert len(domains) == len(pids) == 2 and {p for r in samples for p in r['pids']} == pids
print('Thor ledger verified: listener, WebRTC, weight refusal, live Chat, retry and cleanup.')
plan = read('plan.json')
previous_plan = read(d.parent / 'serve-live-distribution-20261214/plan.json')
assert plan['source_commit'] == (d/'code.txt').read_text().strip()
assert plan['live_workers']['record'] == (d/'workers.json').relative_to(root).as_posix()
assert plan['live_workers']['sha256'] == hashlib.sha256((d/'workers.json').read_bytes()).hexdigest()
assert plan['live_workers']['files'] == after
assert plan == dict(previous_plan, source_commit=plan['source_commit'], live_workers=plan['live_workers'])
goal = read(root/'docs/serve-master-goals-v2.json')
release = goal['execution_queue']['next_integrated_release']
assert release['live_distribution']['plan_sha256'] == hashlib.sha256((d/'plan.json').read_bytes()).hexdigest()
assert release['live_distribution']['record'] == plan['live_workers']['record']
assert release['protocol_preview']['reviewed_input_sha256'] == hashlib.sha256((d/'preview.json').read_bytes()).hexdigest()
