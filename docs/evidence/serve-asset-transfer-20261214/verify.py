"""Recompute shared staging guards, kernel boundaries, service continuity and recovery."""
import gzip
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
assert len(native['changed']) == 25
host = decompress('host.log').decode()
assert all('warning:' not in log and 'error:' not in log for log in (build, host))
assert build.splitlines()[-1] == 'built ' + native['candidate_engine']
assert host.splitlines()[-1].endswith('Linking CXX executable q4t_model_asset_tests')
objects = [line.split()[1] for line in build.splitlines() if line.startswith('compiled ')]
assert len(objects)==125 and sorted(objects)==native['recompiled']
assert set(read('intermediates.json')) >= set(objects)
prior = sources.copy()
for name,(old,new) in native['changed'].items():
    assert old != new == sources[name] == sha256((ROOT/name).read_bytes()).hexdigest()
    prior[name] = old
assert prior == json.loads(gzip.decompress((D.parent/'serve-auxiliary-reservations-20261214/sources.json.gz').read_bytes()))
assert identity(prior) == native['prior_protocol']
registered = {}
for role in ('primary','fallback'):
    before = pair[role]
    original = json.loads(gzip.decompress((F/(role+'-inputs.json.gz')).read_bytes()))
    registered[role] = original
    assert before['manifest'] == issued[role]
    assert identity(original) == before['protocol'] == read(E/'registration/packages.json')[role]['protocol']
    assert len(before['inputs']) == 29 and set(before['inputs']) >= native['changed'].keys()
    for path, pin in before['inputs'].items():
        assert pin == original[path]
        if path.endswith('.cpp') and path in native['changed']:
            assert 'CMakeFiles/q4t_server.dir/'+path+'.o' in objects
preview = read('preview.json')
primary, fallback = registered['primary'], registered['fallback']
assert preview['changes'] == {p:h for p,h in sources.items() if primary[p] != h}
assert len(preview['changes']) == 55
keep = {p:h for p,h in fallback.items() if primary[p] != h}
assert len(keep) == 3 and keep == preview['retained_fallback_inputs']
assert not keep.keys() & preview['changes'].keys()
assert preview['bindings']['candidate']['primary']['protocol_sha256'] == native['candidate_protocol']
assert preview['bindings']['candidate']['fallback']['protocol_sha256'] == identity(sources | keep)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert all(r['status'] == 'needs_review' for r in preview['transitions'])
assert len(preview['transitions']) == 6
names = (D/'metadata.txt').read_text().splitlines()
assert len(set(names)) == len(names) == 54
assert 'model_assets_staging_keeps_metadata_and_exact_lease_limits' in names
assert (D/'metadata.log').read_text().splitlines()==[
    *('[PASS] '+name for name in names), '54 tests, 54 passed, 0 failed, 0 skipped']
kernel = read('kernel.json')
assert kernel['workers_reaped'] and kernel['root_removed']
assert kernel['events_before'] == kernel['events_after'] and not any(kernel['events_after'].values())
assert len(kernel['tests']) == len(set(kernel['tests'])) == 6
assert kernel['tests'] == ['model_assets_'+group+'_headroom_'+point
                            for group in ('live','shared')
                            for point in ('after_wait','after_metadata','during_weight_transfer')]
phases = ['queued','metadata','transfer','shared-queued','shared-metadata','shared-transfer']
assert [row['point'] for row in kernel['samples']]==[p for k in phases for p in ('begin', k)]
catalog = 6193+330+142+2776833+1671853+12487+1876091704
for row in kernel['samples']:
    phase = row['point']
    headroom = row['limit_bytes'] - row['current_bytes']
    if phase=='begin':
        assert row['limit_bytes']==5*1024*MIB and headroom>2*1876091704+(512+225)*MIB
    elif phase.startswith('shared-'):
        assert headroom==2420*MIB
        assert catalog+512*MIB < headroom < catalog+(512+225)*MIB-row['current_bytes']
    else:
        assert row['limit_bytes']==128*MIB and 0<headroom<catalog
    if phase.endswith('transfer'):
        assert row['peak_rss_kib']>24*1024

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
assert business['growth_before_limit']>220*MIB
assert business['fixture_sha256']==sha256((ROOT/'tests/fixtures/asr/asr_zh.wav').read_bytes()).hexdigest()
assert business['fixture_sha256']==read('test-inputs.json')['fixture']
assert business['upgrades']==[dict(label='first',tenant='alpha',status=101,upgrade_verified=True)]
assert business['pongs']==['after-refusal','after-chat','after-retry']
for label,point in snapshots.items():
    assert point['reserved']==(0 if label in ('ready','drained') else charge)
    if label in ('isolated','chat_isolated'):
        assert point['limit']<4096*MIB
    else:
        assert point['limit']==24576*MIB
assert read('refused.wire')['error']['message']=='ASR asset resources unavailable'
assert read('refused.wire')['error']['code']=='asr_resource_exhausted'
assert business['refusal']==dict(status=503,error='asr_resource_exhausted')
assert business['chat']==dict(status=200,tenant='alpha',answer='42')
chat=read('chat.wire')['choices'][0]
assert chat['message']['content'].strip()=='42' and chat['finish_reason']=='stop'
states=business['asr']
for label,state,attempts,failures in [('initial','configured',0,0),('inflight','loading',2,0),
                                      ('isolated','degraded',2,1),('recovered','ready',3,1)]:
    item=states[label]
    assert item['state']==state and item['load_attempts']==attempts and item['load_failures']==failures
    assert item['core_readiness_dependency'] is False and item['compute_failures']==0
assert states['isolated']['device_bytes']==0 and states['isolated']['reason']=='asr_resource_exhausted'
last=states['recovered']
assert last['device_bytes']>0 and not last['asset_cleanup_pending'] and last['reason']=='none'
answer=read('answer.wire')
assert answer['text']=='甚至出现交易几乎停滞的情况。'
assert business['recovery']==dict(status=200,text=answer['text'])
assert answer['languages']==[{'code':'zh'}] and answer['usage']['input_token_details']['audio_tokens']>0
assert answer['usage']['total_tokens']==answer['usage']['input_tokens']+answer['usage']['output_tokens']
print(f'54 contracts and 6 kernel checks. ASR failure, Chat, same-process ASR retry. {duration:.1f}s, {len(queries)} samples.')
