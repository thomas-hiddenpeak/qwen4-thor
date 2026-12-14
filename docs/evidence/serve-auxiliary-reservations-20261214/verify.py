"""Check the two admission orders, independent vector reference and release of resources."""
import gzip, math, struct
from hashlib import sha256
import json
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[2]
E = D.parent/'serve-inference-contract-release-20261214'
F = D.parent/'serve-recovery-distribution-20261214'
MIB = 1024**2


def read(name):
    return json.loads((D/name).read_bytes())


def decompress(name):
    return gzip.decompress((D/(name+'.gz')).read_bytes())


def identity(sources):
    return sha256(''.join(f'{p}:{h}\n' for p,h in sorted(sources.items())).encode()).hexdigest()


native = read('native.json')
pair = read('registered.json')
issued = read(E/'issued.json')['publication']
build = decompress('build.log').decode()
raw = decompress('sources.json')
assert sha256(raw).hexdigest() == native['candidate_sources_sha256']
sources = json.loads(raw)
assert len(sources) == native['native_inputs'] == 1152
assert identity(sources) == native['candidate_protocol']
assert len(native['changed']) == 21
refresh = decompress('refresh.log').decode()
assert all('warning:' not in log and 'error:' not in log for log in (build, refresh))
assert refresh.splitlines()[-1] == 'built ' + native['candidate_engine']
objects = [l.split()[1] for l in build.splitlines() if l.startswith('compiled ')]
assert len(objects) == 109 and sorted(objects) == native['recompiled']
assert set(read('intermediates.json')) >= set(objects)
initial = read('prior-native.json')
initial_raw = decompress('prior-sources.json')
assert sha256(initial_raw).hexdigest() == initial['candidate_sources_sha256']
assert identity(json.loads(initial_raw)) == initial['candidate_protocol']
assert build.splitlines()[-1] == 'built ' + initial['candidate_engine']
assert {k for k, v in json.loads(initial_raw).items() if v != sources[k]} == {
    'src/server/chat_embedding_backend.cpp'}
updated = [l.split()[1] for l in refresh.splitlines() if l.startswith('compiled ')]
assert len(updated) == 8 and set(updated) <= set(objects)
assert 'CMakeFiles/q4t_server.dir/src/server/chat_embedding_backend.cpp.o' in updated
prior = sources.copy()
for name,(old,new) in native['changed'].items():
    assert old != new == sources[name] == sha256((ROOT/name).read_bytes()).hexdigest()
    prior[name] = old
assert prior == json.loads(gzip.decompress((D.parent/'serve-realtime-headroom-20261214/sources.json.gz').read_bytes()))
assert identity(prior) == native['prior_protocol']
registered = {}
for role in ('primary','fallback'):
    before = pair[role]
    original = json.loads(gzip.decompress((F/(role+'-inputs.json.gz')).read_bytes()))
    registered[role] = original
    assert before['manifest'] == issued[role]
    assert identity(original) == before['protocol'] == read(E/'registration/packages.json')[role]['protocol']
    assert len(before['inputs']) == 25 and set(before['inputs']) >= native['changed'].keys()
    for path, pin in before['inputs'].items():
        assert pin == original[path]
        if path.endswith('.cpp') and path in native['changed']:
            assert 'CMakeFiles/q4t_server.dir/'+path+'.o' in objects
preview = read('preview.json')
primary, fallback = registered['primary'], registered['fallback']
assert preview['changes'] == {p:h for p,h in sources.items() if primary[p] != h}
assert len(preview['changes']) == 39
keep = {p:h for p,h in fallback.items() if primary[p] != h}
assert len(keep) == 3 and keep == preview['retained_fallback_inputs']
assert not keep.keys() & preview['changes'].keys()
assert preview['bindings']['candidate']['primary']['protocol_sha256'] == native['candidate_protocol']
assert preview['bindings']['candidate']['fallback']['protocol_sha256'] == identity(sources | keep)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert all(r['status'] == 'needs_review' for r in preview['transitions'])
assert len(preview['transitions']) == 6
for name,count in [('unit',264),('speech',13)]:
    lines = (D/(name+'.log')).read_text().splitlines()
    assert lines[-1] == f'{count} tests, {count} passed, 0 failed, 0 skipped'
    assert len({l for l in lines if l.startswith('[PASS] ')}) == count
    if name == 'unit':
        for case in ('realtime_and_loader_cannot_spend_the_same_headroom',
                     'optional_growth_rollback_and_upload_recheck',
                     'small_optional_claim_respects_existing_guard_only',
                     'optional_observer_failure_and_overflow_leave_control_available'):
            assert '[PASS] http_'+case in lines
    else:
        assert '[PASS] speech_upload_preserves_other_claims_without_recharging_its_own' in lines

result = read('result.json')
lease = read('lease.json')
worker = lease['nvml_session']
assert lease['status'] == 'COMPLETED'
assert lease['child_returncode'] == 0 and lease['compute_backend'] == 'nvml'
assert worker['worker_reaped'] and worker['status'] == 'OK'
events = [json.loads(l) for l in decompress('events.jsonl').splitlines()]
duration = events[-1]['monotonic'] - events[0]['monotonic']
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < duration < 420 and events[-1]['status'] == lease['status']
assert not any(row.get('conflicts') or row.get('unreadable_processes') for row in events)
queries = [json.loads(l) for l in decompress('nvml-queries.jsonl').splitlines()]
assert len(queries) == worker['completed_queries'] == worker['queries']
assert all(row['status']=='OK' and row['worker_pid']==worker['worker_pid'] for row in queries)
assert {tuple(row['pids']) for row in queries} == {(),(result['pid'],)}
assert result['registered_revision'] == 782 and result['registered_engine'] == issued['engine']
assert result['manifest'] == issued['primary'] and result['starts'] == 1
assert result['engine'] == native['candidate_engine'] and result['ingress'] == native['ingress']
assert result['protocol'] == native['candidate_protocol']
assert len(result['protected']) == issued['protected_files'] == 13
assert result['ports_free'] and result['protected_unchanged'] and result['model_exit'] == 0
domain = read('domain.json')
assert read('cleanup.json') == dict(removed=True,child=0,domain=domain['domain_id'])
business = read('business.json')
snapshots = {v['label']: v for v in business['observations']}
assert business['restored'] and not any(business['events'].values())
assert all(v['pid'] == result['pid'] and v['ready'] == 200 and v['events']==business['events']
           for v in snapshots.values())
charge = business['charge']
assert charge == 225*MIB
assert result['status'] == business['status'] == 'PASS' and result['business'] == business
need = 2 * 1191586416 + 512*MIB
assert business['load_required'] == need
assert len({s['limit'] for label,s in snapshots.items() if label not in ('ready','warm')}) == 1
assert snapshots['ready']['limit'] == snapshots['warm']['limit'] == 24576*MIB
for label in ('held','retained','chat_isolated','released','retry'):
    assert need < snapshots[label]['headroom'] < need + charge
for label in ('uploading','refusal_uncharged'):
    assert charge + 512*MIB < snapshots[label]['headroom'] < need + charge
for label,s in snapshots.items():
    expected = charge if label in ('held','retained','chat_isolated','readmitted') else 0
    assert s['reserved'] == expected
assert business['blocked_embedding'] == dict(status=503,error='embedding_resource_exhausted')
assert read('refused.wire')['error']['code'] == 'embedding_resource_exhausted'
assert read('refused.wire')['error']['message'] == 'Embedding host memory admission unavailable'
assert read('during_load.wire')['error']['code'] == 'memory_pressure'
assert read('during_load.wire')['error']['message'] == 'WebSocket memory unavailable'
assert [v['status'] for v in business['upgrades']] == [101,503,101]
assert all(v['tenant']=='alpha' and v.get('upgrade_verified',False)==(v['status']==101) for v in business['upgrades'])
assert business['pongs'] == ['after-refusal','after-chat','after-load']
for case in ('warmup','chat'):
    answer = read(case+'.wire')['choices'][0]
    assert answer['message']['content'].strip() == business[case]['answer'] == '42'
    assert answer['finish_reason'] == 'stop' and business[case]['status'] == 200
health = business['embedding_health']
for label,expected,attempts in [('initial','configured',0),('isolated','degraded',1),
                                ('inflight','loading',2),('still_loading','loading',2),
                                ('recovered','ready',2)]:
    item = health[label]
    assert item['state'] == expected and item['load_attempts'] == attempts
    assert item['load_failures'] == int(label != 'initial')
    assert not item['core_readiness_dependency']
assert health['isolated']['reason']=='embedding_resource_exhausted' and health['isolated']['device_bytes']==0
assert health['recovered']['reason']=='none' and health['recovered']['device_bytes']>0
assert business['recovered_embedding'] == 200
response = read('answer.wire')
assert response['model'] == read('embedding.json')['model'] == 'qwen3-embedding-0.6b'
assert read('embedding.json')['input'] == '!'
assert response['usage']['total_tokens']==response['usage']['prompt_tokens']>0
assert len(response['data']) == 1 and response['data'][0]['index']==0
x = response['data'][0]['embedding']
data = decompress('reference.bf16')
assert sha256(data).hexdigest() == '674fb389dd9a50243e8ba1b216ff7eb66c2a82f077e311bb50702a1e0376982e'
values = [struct.unpack('<f',struct.pack('<I',v<<16))[0] for v in struct.unpack('<1024H',data)]
norm = math.sqrt(math.fsum(v*v for v in values))
target = [v/norm for v in values]
assert len(x)==1024 and all(map(math.isfinite,x))
norm2 = math.fsum(v*v for v in x)
cosine = math.fsum(a*b for a,b in zip(x,target))
maximum = max(abs(a-b) for a,b in zip(x,target))
assert business['quality'] == dict(cosine=cosine, maximum=maximum, norm2=norm2,
                                   dimensions=len(x), reference_sha256=sha256(data).hexdigest())
assert abs(norm2-1)<2e-6 and cosine>=.999 and maximum<=.005
print(f'277 contracts, two admission orders, {duration:.1f}s, {len(queries)} NVML samples, cosine {cosine:.8f}.')
print('One model generation. Protected state unchanged. Six sealed migration directions pending.')
