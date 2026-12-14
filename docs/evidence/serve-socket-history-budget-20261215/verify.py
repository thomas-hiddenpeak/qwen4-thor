"""Verify the history workspace, retry, tool reply and lease on Thor."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-matroska-selection-20261215'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


old, new = read(parent / 'native.json'), read('native.json')
required = check(old, new, read(parent / 'intermediates.json'))
assert required == []
reuse = read('direct-plan.json')['reuse_direct']
assert not reuse
assert new['gateway_source'] == hashlib.sha256((root / 'src/service/ingress_main.cpp').read_bytes()).hexdigest()
assert new['previous_archive'] == old['lib'] and new['prior'] == old['candidate_engine']
assert read('verified.json') == dict(rebuild_direct=required, reuse_direct=reuse, files_verified=True)
assert new['prior'] == old['candidate_engine'] == read(parent / 'native.json')['candidate_engine']
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert set(delta) == {
    'include/q4t/server/responses_websocket.h', 'include/q4t/server/responses_websocket_session.h',
    'src/server/responses_websocket_session.cpp', 'src/server/responses_state.cpp'}
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert len(updated) == 1 and updated == {k:v for k,v in delta.items() if k in semantics}
for k,v in updated.items():
    assert semantics[k] == v[1] == hashlib.sha256((root / k).read_bytes()).hexdigest()
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
def compiled_in(filename):
    log = (d / filename).read_text()
    assert 'warning:' not in log and 'error:' not in log
    return sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))


compiled = compiled_in('build.log')
graph = read('graph.json')
assert not graph['missing'] and not graph['additional'] and graph['checked'] == 652
assert len(compiled) == 11 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 108 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6

assert not compiled_in('unit-build.log')
cases = (d / 'selected.txt').read_text().splitlines()
assert len(set(cases)) == len(cases) == 30
assert {'responses_websocket_history_pressure_keeps_same_lane_retryable',
        'responses_websocket_stateless_lineage_is_scoped_and_connection_local',
        'responses_websocket_pressure_before_parse_and_at_dequeue'} <= set(cases)
assert (d / 'unit.log').read_text().splitlines() == [
    *['[PASS] ' + name for name in cases], '30 tests, 30 passed, 0 failed, 0 skipped']

for stage, lib in [('before', old['lib']), ('after', new['lib'])]:
    label, linked, executable, source = (d / f'probe-{stage}.log').read_text().splitlines()[-1].split()
    assert (label, linked) == (stage, lib)
    assert source == hashlib.sha256((d / 'probe.cpp').read_bytes()).hexdigest()
    rows = [json.loads(line) for line in (d / f'{stage}.jsonl').read_text().splitlines()]
    assert len(rows) == 6
    assert {(r['dense'], r['room_mib']) for r in rows} == {(v,m) for v in (False,True) for m in (0,4,128)}
    for row in rows:
        charge = (51601580 if row['dense'] else 801584) if stage == 'after' else 0
        blocked = charge > row['room_mib'] << 20
        assert row['denied'] is blocked and row['claims'] == 2 - int(blocked)
        assert row['need'] == row['held'] == charge and row['total'] == 2
        assert row['wire'] == 79 and row['history'] == 200014 - int(row['dense'])
        assert row['remaining'] == 0

previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
samples = [json.loads(line) for line in decompress('nvml.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 40
from tools.evalscope.nvml_process_query import verify_lease_samples
verify_lease_samples(lease, samples)
assert all(r['status'] == 'OK' for r in samples)
result = read('result.json')
assert {p for r in samples for p in r['pids']} == {result['pid']}
domain = read('domain.json')
assert read('cleanup.json') == dict(domain=domain['domain_id'], removed=True, child=0)
assert not domain['policy']['physical_ram_limit']
assert domain['policy']['service']['memory_high_bytes'] == 20 << 30
assert domain['policy']['service']['memory_max_bytes'] == 24 << 30
assert result['model_exit'] == 0 and result['starts'] == 1
assert result['protected_unchanged'] and len(result['protected']) == 13
assert result['ports_free'] and result['protected'] == read(previous_run / 'result.json')['protected']
assert result['registered_revision'] == 782 and result['registered_engine'] == new['registered_782']
assert result['engine'] == new['candidate_engine'] and result['protocol'] == new['candidate_protocol']
assert result['ingress'] == new['ingress']
assert result['worker_sha256'] == read('../serve-live-worker-memory-20261214/workers.json')['binaries']
business = read('business.json')
assert business['model_pid'] == result['pid'] and business['ingress_pid'] > 0
assert result['status'] == business['status'] == 'PASS' and result['business'] == business
assert business['client'] == '16.0' and business['no_kernel_pressure']
assert business['tool_reads'] == 1 and business['revision'] == 782
registration = d.parent / 'serve-inference-contract-release-20261214/issued.json'
assert hashlib.sha256(registration.read_bytes()).hexdigest() == business['record_sha256']
assert read(registration)['publication']['publication_revision'] == business['revision']
obs = business['observations']
index = {o['label']: o for o in obs}
assert list(index) == [
    'ready', 'open', 'lookup_created', 'after_lookup', 'limited', 'after_refusal',
    'restored', 'retry_created', 'after_retry', 'independent_created', 'after_independent', 'drained']
for o in obs:
    assert not any(o['events'].values()) and o['ready'] == 200 and o['hard'] == 24 << 30
    assert o['headroom'] == o['limit'] - o['current'] > 550 << 20
    if o['label'] in ('limited', 'after_refusal'):
        assert o['limit'] == index['limited']['limit'] and o['headroom'] < o['optional']
    else:
        assert o['limit'] == 20 << 30
    if o['label'] in ('ready', 'drained'):
        assert o['body'] == o['realtime'] == o['active'] == 0 and o['optional'] == 4 << 30
    else:
        assert o['realtime'] == 232 << 20 and o['optional'] >= (4 << 30) + o['realtime']
for name in ['open','after_lookup','limited','after_refusal','restored','after_retry','after_independent']:
    row = index[name]
    assert row['optional'] == index['open']['optional'] and row['body'] == row['active'] == 0
assert index['drained']['started'] == index['drained']['reaped'] == 2
assert index['lookup_created']['body'] > 65536
assert index['retry_created']['body'] == 670 and index['independent_created']['body'] < 65536
assert index['independent_created']['optional'] == index['open']['optional']
assert index['after_lookup']['started'] == index['after_refusal']['started'] == 1
assert index['retry_created']['optional'] - index['open']['optional'] == 316096
requests, responses = {}, {}
assert [v['label'] for v in business['requests']] == ['lookup', 'refused', 'retry', 'independent']
for req in business['requests']:
    label = req['label']
    wire = decompress(label + '.request.json.gz')
    assert len(wire) == req['size'] and hashlib.sha256(wire).hexdigest() == req['sha256']
    request = requests[label] = json.loads(wire)
    assert request['type'] == 'response.create' and request['store'] is False
    frames = [json.loads(line) for line in decompress(label + '.events.jsonl.gz').splitlines()]
    if label == 'refused':
        assert frames == [business['rejection']] and len(wire) == 700
        event, = frames
        assert event['type'] == 'error' and event['status'] == 503 and event['stream_id'] == request['stream_id'] == 'work'
        assert event['error']['code'] == 'body_capacity_exhausted'
        continue
    assert all(v.get('stream_id') == request['stream_id'] for v in frames)
    assert frames[0]['type'] == 'response.created' and frames[-1]['type'] == 'response.completed'
    assert not any(v['type'] in ('response.failed','error','response.incomplete') for v in frames)
    response = responses[label] = frames[-1]['response']
    assert response['id'] == frames[0]['response']['id'] and response['usage']['output_tokens'] > 0
assert decompress('refused.request.json.gz') == decompress('retry.request.json.gz')
assert requests['lookup']['stream_id'] == requests['retry']['stream_id'] == 'work'
assert len(requests['lookup']['input']) > 70000
assert requests['independent']['input'].strip() == 'What is 17 + 25? Reply with just the number.'
call, = [v for v in responses['lookup']['output'] if v['type'] == 'function_call']
assert call['name'] == 'read_release_record' and json.loads(call['arguments']) == {}
returned, = requests['retry']['input']
assert returned['type'] == 'function_call_output' and json.loads(returned['output']) == {'publication_revision':782}
assert returned['call_id'] == business['call_id'] == call['call_id']
assert responses['lookup']['id'] == business['tool_response'] == requests['retry']['previous_response_id']
assert responses['retry']['previous_response_id'] == responses['lookup']['id']
for label, expected, field in [('retry','782','answer'), ('independent','42','arithmetic')]:
    assert responses[label]['id'] == business['other' if label == 'independent' else label]
    text = ''.join(p['text'] for v in responses[label]['output'] if v['type'] == 'message'
                   for p in v['content'] if p['type'] == 'output_text')
    assert text.strip() == business[field] == expected
log = (d / 'model.log').read_text()
assert log.count(' event=registered ') == log.count(' outcome=success reason=completed ') == 3
for response in responses.values():
    assert log.count('id=' + response['id'] + ' event=registered ') == 1
assert 'shutdown complete (0 in-flight remaining)' in log
print('30 native cases, 6 comparisons, direct WSS refusal before execution, retry 782, independent 42 and cleanup OK')
