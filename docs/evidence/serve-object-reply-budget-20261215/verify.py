"""Verify object read admission, tenant isolation and lease on Thor."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-payload-read-budget-20261215'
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
first = (d / 'first-unit.log').read_text().splitlines()
assert first[-1] == '79 tests, 60 passed, 19 failed, 0 skipped'
assert [x.split()[1] for x in first if x.startswith(('[PASS]', '[FAIL]'))] == cases
failed = [x.split()[1] for x in first if x.startswith('[FAIL]')]
assert len(failed) == 19 and any('GrammarContinues()' in x for x in first)
assert (d / 'recheck.log').read_text().splitlines() == [
    *['[PASS] ' + name for name in failed], '19 tests, 19 passed, 0 failed, 0 skipped']
assert len(set(read('test-binaries.json').values())) == 5
assert (d / 'fault.log').read_text().splitlines() == [
    'short object_transport_error unavailable 1 1',
    'remote object_reply_memory_exhausted unavailable 1 0',
    'copy object_reply_memory_exhausted ready 0 3']
margin = 512 << 20
for stage in ['before','after']:
    rows = [json.loads(line) for line in (d / f'{stage}.jsonl').read_text().splitlines()]
    assert [r['case'] for r in rows] == [
        'frame', 'tiny', 'tree', 'plain', 'dense', 'overlap', 'foreign',
        'list', 'write', 'receipt', 'retry', 'retry_dense', 'page']
    for r in rows:
        fixed, case = stage == 'after', r['case']
        expected = (200, '')
        if case == 'foreign':
            expected = (404, 'object_not_found')
        elif fixed and case in ('frame','tree','dense','overlap','list'):
            expected = (503, 'object_reply_memory_exhausted')
        assert (r['http'], r['code']) == expected
        assert r['remaining'] == 0 and r['workers'] == 1 and r['ready'] and not r['unknown']
        assert (r['reply_bytes'] == 4) == (r['http'] != 200)
        assert r['checks'] == (int(case == 'overlap') if not fixed else {
            'tiny':0, 'foreign':0, 'write':0, 'frame':1, 'list':1, 'tree':2, 'dense':2
        }.get(case,3))
        if not r['checks']:
            assert r['observed'] == 0
        elif fixed:
            assert r['observed'] > margin
    by = {row['case']:row for row in rows}
    assert by['plain']['reply_bytes'] == by['retry']['reply_bytes'] == 196774
    assert by['retry_dense']['reply_bytes'] == 196745
    if fixed:
        assert by['frame']['observed'] < margin + (256 << 10) < by['tree']['observed']
        assert by['plain']['observed'] < margin + (4 << 20) < by['dense']['observed']
        assert by['overlap']['observed'] > margin + (4 << 20)

previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
samples = [json.loads(line) for line in decompress('nvml.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 51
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
assert business['rejection'] == 'object_reply_memory_exhausted'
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
large = root_path + '/' + parsed['create.wire']['id'] + '/items'
small = root_path + '/' + parsed['tiny.wire']['id'] + '/items'
assert large != small
requests = [
    ('create','alpha','POST',root_path,200), ('tiny','alpha','POST',root_path,200),
    ('baseline','alpha','GET',large,200), ('denied','alpha','GET',large,503),
    ('foreign','beta','GET',large,404), ('small','alpha','GET',small,200),
    ('online','beta','POST','/v1/chat/completions',200), ('retry','alpha','GET',large,200)]
assert [(r['name'],r['tenant'],r['method'],r['path'],r['status']) for r in business['requests']] == requests
assert business['document'] == 'docs/HISTORY_STATUS_2026-09-24_CORRECTNESS.md'
doc = (root / business['document']).read_bytes()
assert len(doc) == business['bytes'] == 95259
assert business['sha256'] == hashlib.sha256(doc).hexdigest()
data = parsed['create.json']['items'][0]['content'][0]['file_data']
assert len(data) == business['encoded'] == 127012 and base64.b64decode(data, validate=True) == doc
assert wire['baseline.wire'] == wire['retry.wire'] and '_q4t_application_payload' not in wire['retry.wire']
item, = parsed['retry.wire']['data']
assert item['id'] == business['item'] and item['content'][0]['file_data'] == data
assert 'q4t record' in wire['small.wire']
for name in ['denied.wire','foreign.wire']:
    assert set(parsed[name]) == {'error'}
assert parsed['denied.wire']['error']['code'] == business['rejection']
choice, = parsed['online.wire']['choices']
assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
print('Verified 79 tests, 13 comparison pairs, 3 transport controls, 8 TLS requests and cleanup')
