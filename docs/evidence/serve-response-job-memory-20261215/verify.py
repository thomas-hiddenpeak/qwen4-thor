"""Verify the native and TLS Responses background job admission and cleanup evidence."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-responses-parse-memory-20261215'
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
assert required == ['CMakeFiles/q4t.dir/src/main.cpp.o']
expected = read('direct-plan.json')['reuse_direct']
assert len(expected) == 6
reuse = {k:v for k,v in expected.items() if k not in required}
assert len(reuse) == 5 and all(k.startswith('CMakeFiles/q4t_ingress.dir/') for k in reuse)
assert all(new['retained'][k] == read(parent / 'intermediates.json')[k] == v for k,v in reuse.items())
assert "AssertionError: {'CMakeFiles/q4t.dir/src/main.cpp.o'}" in (d / 'direct-mismatch.log').read_text()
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
    'include/q4t/server/responses_execution.h', 'include/q4t/server/responses_jobs.h',
    'src/server/chat_server.cpp', 'src/server/chat_metrics.cpp', 'src/server/chat_preflight.cpp',
    'src/server/responses_execution.cpp', 'src/server/responses_jobs.cpp'}
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert len(updated) == 5 and updated == {k:v for k,v in delta.items() if k in semantics}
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
assert len(compiled) == 102 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 104 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert compiled_in('unit-build.log') == compiled_in('retry-build.log') == []
selected = (d / 'selected.txt').read_text().splitlines()
failed, = (d / 'retry.txt').read_text().splitlines()
assert failed == 'responses_jobs_shared_budget_rejects_then_releases_both_owners'
assert len(selected) == len(set(selected)) == 57 and failed in selected
original = (d / 'unit-first.log').read_text()
fixed = (d / 'unit-retry.log').read_text()
assert '57 tests, 56 passed, 1 failed, 0 skipped' in original
assert '[FAIL] ' + failed + ': Invalid background execution limits' in original
assert '1 tests, 1 passed, 0 failed, 0 skipped' in fixed
assert [line[7:] for line in fixed.splitlines() if line.startswith('[PASS] ')] == [failed]
assert {line[7:] for line in original.splitlines() if line.startswith('[PASS] ')} == set(selected) - {failed}
def units(phase):
    return {Path(name).name: sha for sha,name in (l.split() for l in
        (d / ('test-objects.' + phase)).read_text().splitlines())}
prior, final = units('before'), units('after')
assert prior.keys() == final.keys() and len(prior) == 7
assert {k for k in prior if prior[k] != final[k]} == {'server_responses_jobs_test.o'}

for label, native in [('before', old), ('after', new)]:
    log = (d / ('probe-' + label + '.log')).read_text()
    name, library, executable, source = log.strip().splitlines()[-1].split()
    assert name == label and library == native['lib'] and len(executable) == 64
    assert source == hashlib.sha256((d / 'probe.cpp').read_bytes()).hexdigest()
    assert 'warning:' not in log and 'error:' not in log
    rows = [json.loads(line) for line in (d / (label + '.jsonl')).read_text().splitlines()]
    assert [r['room_mib'] for r in rows] == [0, 16]
    for r in rows:
        admitted = label == 'before' or r['room_mib'] == 16
        assert r['local'] == 1051135 and r['after'] == 0
        assert r['peak'] == (0 if label == 'before' else (512 << 20) + 1223982)
        assert r['held'] == (1223982 if label == 'after' and admitted else 0)
        assert r['owned'] == r['started'] == r['transfers'] == int(admitted)
        if admitted:
            assert r['http'] == r['saved'] == 200 and r['status'] == 'cancelled'
        else:
            assert r['http'] == 503 and r['code'] == 'background_input_memory_exhausted'
            assert r['saved'] == 404 and r['status'] == 'object_not_found'


previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 420
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 37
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
assert business['no_kernel_pressure']
rows = business['observations']
assert [r['label'] for r in rows] == [
    'baseline', 'limited', 'rejected', 'survived', 'restored', 'owned', 'complete']
for i, r in enumerate(rows):
    jobs = r['jobs']
    assert r['ready'] == 200 and r['hard'] == 24 << 30 and jobs['state'] == 'ready'
    assert r['events'] == rows[0]['events'] and not r['active'] and not r['body']
    assert r['headroom'] == r['limit'] - r['current'] > 0
    if i in (1, 2, 3):
        assert r['headroom'] < r['optional'] and r['limit'] == rows[1]['limit'] < 20 << 30
    else:
        assert r['limit'] == 20 << 30
    assert jobs['input_memory_rejections'] == int(i >= 2)
    assert not jobs['uncertain'] and not jobs['recovery_pending']
    assert jobs['owned'] == int(i == 5)
    assert jobs['input_reserved_bytes'] == (46029 if i == 5 else 0)
    assert jobs['input_bytes'] == (3115 if i == 5 else 0)
    assert r['optional'] == (4 << 30) + jobs['input_reserved_bytes']

requests = business['requests']
assert [(r['name'], r['status'], r['tenant']) for r in requests] == [
    ('denied',503,'alpha'), ('online',200,'beta'), ('admitted',200,'alpha'),
    ('foreign',404,'beta'), ('read-00',200,'alpha'), ('read-01',200,'alpha')]
for r in requests[:3]:
    online = r['name'] == 'online'
    assert r['method'] == 'POST' and r['path'] == ('/v1/chat/completions' if online else '/v1/responses')
    assert r['bytes'] == (d / ('chat.json' if online else 'create.json')).stat().st_size
assert read('create.json')['input'] == read('chat.json')['messages'][0]['content']
assert read('create.json')['background'] and read('create.json')['store']
assert 'id' not in read('denied.wire')
assert read('denied.wire')['error']['code'] == business['rejection'] == 'background_input_memory_exhausted'
assert read('foreign.wire')['error']['code'] == 'object_not_found' and 'output' not in read('foreign.wire')
created, first, done = (read(f + '.wire') for f in ('admitted', 'read-00', 'read-01'))
assert created['status'] == 'queued' and first['status'] in ('queued', 'in_progress')
assert created['id'] == first['id'] == done['id'] and done['status'] == 'completed'
assert all(r['method'] == 'GET' and r['path'] == '/v1/responses/' + done['id'] for r in requests[3:])
choice, = read('online.wire')['choices']
assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == business['arithmetic'] == '42'
assert ''.join(p['text'] for item in done['output'] if item['type']=='message'
               for p in item['content'] if p['type']=='output_text').strip() == business['answer'] == '42'
log = (d / 'model.log').read_text()
assert log.count(' event=registered ') == log.count(' outcome=success reason=completed ') == 2
for response in (done, read('online.wire')):
    assert log.count('id=' + response['id'] + ' event=registered ') == 1
assert 'shutdown complete (0 in-flight remaining)' in log
print('57 distinct native cases, admission probe, TLS refusal, chat, retry, isolation and release OK')
