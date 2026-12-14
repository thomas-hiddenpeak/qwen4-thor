"""Verify object write admission, tenant isolation and lease on Thor."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-object-reply-budget-20261215'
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
assert set(delta) == {'src/server/object_store.cpp'}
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
assert len(compiled) == 8 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 110 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6

assert not compiled_in('unit-build.log')
cases = (d / 'selected.txt').read_text().splitlines()
assert len(set(cases)) == len(cases) == 79
assert {'conversation_api_large_inline_body_round_trips_after_store_restart',
        'application_payload_read_bounds_snapshot_by_declared_string_size',
        'object_application_expanded_page_budget_preserves_next_cursor',
        'object_store_lost_receipt_preserves_commit_uncertainty',
        'object_store_corruption_is_not_missing_or_success'} <= set(cases)
assert cases == (parent / 'selected.txt').read_text().splitlines()
expected = ['[PASS] ' + name for name in cases]
expected.insert(cases.index('object_controller_stop_cannot_miss_idle_wait_transition'),
                '  idle=1 stop=1 early_notify=0 owner_released=1')
assert (d / 'unit.log').read_text().splitlines() == [
    *expected, '79 tests, 79 passed, 0 failed, 0 skipped']
assert len(set(read('test-binaries.json').values())) == 4
assert (d / 'fault.log').read_text().splitlines() == [
    'short object_transport_error unavailable 1 1',
    'remote object_reply_memory_exhausted unavailable 1 0',
    'copy object_reply_memory_exhausted ready 0 3']
margin = 512 << 20
for stage in ['before','after']:
    rows = [json.loads(line) for line in (d / f'{stage}.jsonl').read_text().splitlines()]
    assert [r['case'] for r in rows] == [
        'frame','tiny','parse','copy','plain','dense','overlap','batch','external',
        'update','ok_batch','ok_external','ok_dense']
    fixed = stage == 'after'
    for r in rows:
        case = r['case']
        denied = fixed and case in ('frame','parse','copy','dense','overlap','batch','external','update')
        assert (r['http'], r['code']) == ((503, 'object_write_memory_exhausted') if denied else (200, ''))
        assert r['delta'] == (0 if denied or case == 'update' else
                              2 if case.endswith('batch') else 4 if case.endswith('external') else 1)
        assert r['remaining'] == 0 and r['workers'] == 1 and not r['unknown']
        assert r['checks'] == (int(case == 'overlap') if not fixed else {
            'tiny':0, 'frame':1, 'parse':2, 'dense':2, 'batch':1, 'external':1,
            'update':1, 'ok_external':4
        }.get(case,3))
        assert (r['observed'] > margin) == (r['checks'] > 0)
    by = {row['case']:row for row in rows}
    if fixed:
        assert by['frame']['observed'] < margin + (512 << 10) < by['parse']['observed']
        assert by['parse']['observed'] < margin + (1300 << 10) < by['copy']['observed']
        assert by['plain']['observed'] < margin + (4 << 20) < by['dense']['observed']
        assert by['overlap']['observed'] > margin + (4 << 20)
    held = by['plain']['observed'] - margin if fixed else 0
    assert (d / (stage+'-lost.log')).read_text().splitlines() == [
        f'cancelled 499 object_commit_unknown {held} 0 1']

previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
samples = [json.loads(line) for line in decompress('nvml.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] > 0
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
import base64
assert business['no_kernel_pressure'] and business['arithmetic'] == '42'
assert business['rejection'] == 'object_write_memory_exhausted'
obs = business['observations']
assert [o['label'] for o in obs] == ['baseline','loaded','limited','rejected','survived','complete']
for o in obs:
    assert o['headroom'] == o['limit'] - o['current'] > 550 << 20
    if o['label'] in ('limited', 'rejected', 'survived'):
        assert o['limit'] == obs[2]['limit'] and o['headroom'] < o['optional']
    else:
        assert o['limit'] == 20 << 30
    health = o['objects']
    assert health['state'] == 'ready' and health['workers_started'] == 1
    assert health['controller_starts'] == 1 and not any(health[k] for k in
        ('workers_reaped','controller_failures','controller_recoveries','auxiliary_cleanup_failures'))
    assert o['optional'] == obs[0]['optional'] and not o['body'] and not o['active']
    assert o['ready'] == 200 and o['hard'] == 24 << 30 and not any(o['events'].values())
wire = json.loads(decompress('wire.json.gz'))
parsed = {name: json.loads(text) for name, text in wire.items()}
root_path = '/v1/conversations'
items = root_path + '/' + parsed['tiny.wire']['id'] + '/items'
other = root_path + '/' + parsed['small.wire']['id'] + '/items'
assert items != other
requests = [
    ('tiny','alpha','POST',root_path,200), ('baseline','alpha','GET',items,200),
    ('denied','alpha','POST',items,503), ('unchanged','alpha','GET',items,200),
    ('foreign','beta','POST',items,404), ('small','beta','POST',root_path,200),
    ('independent','beta','GET',other,200), ('online','beta','POST','/v1/chat/completions',200),
    ('retry','alpha','POST',items,200), ('final','alpha','GET',items,200)]
assert [(r['name'],r['tenant'],r['method'],r['path'],r['status']) for r in business['requests']] == requests
assert business['document'] == 'docs/HISTORY_STATUS_2026-09-21.md'
doc = (root / business['document']).read_bytes()
assert len(doc) == business['bytes'] == 30040
assert business['sha256'] == hashlib.sha256(doc).hexdigest()
data = parsed['append.json']['items'][0]['content'][0]['file_data']
assert len(data) == business['encoded'] == 40056 and base64.b64decode(data, validate=True) == doc
assert len(wire['append.json']) < (64 << 10) < 2 * len(data)
for r in business['requests']:
    if r['name'] in ('denied', 'foreign', 'retry'):
        assert r['bytes'] == len(wire['append.json'])
assert wire['baseline.wire'] == wire['unchanged.wire']
initial, = parsed['baseline.wire']['data']
appended, = parsed['retry.wire']['data']
assert appended['id'] == business['item'] != initial['id']
assert appended['content'][0]['file_data'] == data
assert not parsed['final.wire']['has_more'] and '_q4t_application_payload' not in wire['final.wire']
final = parsed['final.wire']['data']
assert len(final) == 2 and final.count(initial) == final.count(appended) == 1
assert 'q4t record' in wire['independent.wire']
for name in ['denied.wire','foreign.wire']:
    assert set(parsed[name]) == {'error'}
assert parsed['denied.wire']['error']['code'] == business['rejection']
choice, = parsed['online.wire']['choices']
assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
print('Verified 79 tests, 13 comparison pairs, 3 transport controls, lost receipt, 10 TLS requests and cleanup')
