"""Verify the native accept loop, isolated task pressure and same-model TLS recovery."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-optional-high-20261214'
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
assert new['ingress'] == old['ingress']
assert new['retained'] == old['retained'] | {
    'libq4t_runtime.a': old['runtime_rebuild']['candidate']}
assert read('verified.json') == dict(rebuild_direct=[], reuse_direct={}, files_verified=True)
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert list(delta) == ['src/server/chat_http.cpp']
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert set(updated) == {*delta, 'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
for k,v in updated.items():
    assert semantics[k] == v[1] == hashlib.sha256((root / k).read_bytes()).hexdigest()
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
log = (d / 'build.log').read_text()
compiled = sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))
assert 'warning:' not in log and 'error:' not in log
assert len(compiled) == 8 and compiled == new['recompiled'] and set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 82 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert 'CMakeFiles/q4t_server.dir/src/server/chat_http.cpp.o' in compiled
assert 'definitions, targets and link wrappers verified' in (d / 'cmake.log').read_text()
assert read('first-exit.json')['status'] == 'COMMAND_FAILED'
assert read('first-native.json')['prior'] == new['prior']
assert read('first-native.json')['candidate_engine'] != new['candidate_engine']
initial = [json.loads(v) for v in decompress('first-queries.jsonl.gz').splitlines()]
assert len(initial) == read('first-exit.json')['nvml_session']['completed_queries']
assert all(s['status'] == 'OK' and not s['pids'] for s in initial)
assert 'FAIL errno=24 request' in (d / 'first-pressure-after.log').read_text()
assert read('first-probes.json')['pressure-after']['returncode'] == 1
assert {k:v['returncode'] for k,v in read('probes.json').items()} == {
    'pressure-before': 1, 'pressure-after': 0, 'lifecycle': 0}
before = (d / 'pressure-before.log').read_text()
after = (d / 'pressure-after.log').read_text()
for code in [11, 24, 23, 105, 12, 103, 9, 22]:
    prefix = 'PASS' if code in (9, 22) else 'FAIL'
    assert before.count(f'{prefix} errno={code} ') == 1
    assert after.count(f'PASS errno={code} ') == 1
assert 'FAIL' not in after and 'status=503 error=capacity_exhausted' in after
assert 'accept/thread exception: Resource temporarily unavailable' in before
assert 'accept failed: Bad file descriptor' in after
assert after.count('accept under pressure:') == 4
for row in after.splitlines():
    if row.startswith('PASS errno=24 '):
        assert all(int(v.split('=')[1]) > 0 for v in row.split()[2:])
lifecycle = (d / 'lifecycle.log').read_text()
assert '4 tests, 4 passed, 0 failed, 0 skipped' in lifecycle
assert 'unexpected lifecycle failure' in lifecycle
previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 380
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 41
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
held = [business['held_' + tag] for tag in ('before', 'during', 'after')]
assert len({v['local_port'] for v in held}) == 1
assert all(v['status'] == 200 and v['body']['live'] and v['body']['ready'] for v in held)
observations = business['observations']
assert [v['label'] for v in observations] == [
    'before', 'constrained', 'rejected', 'restored', 'complete']
assert [v['limit'] for v in observations] == [512, 1, 1, 512, 512]
assert [v['events']['max'] for v in observations] == [0, 0, 2, 2, 2]
assert all(not any(v['memory'].values()) for v in observations)
assert all(v['current'] > v['limit'] for v in observations[1:3])
assert business['before'] == {'connection_rejections':0, 'operations_connection_rejections':0}
assert business['after'] == {k:1 for k in business['before']}
assert business['operations'] == business['denied']['status'] == 503
for name, prefix in [('operations','operations_'), ('denied','')]:
    err = read(name+'.wire')['error']
    assert err['type'] == 'service_unavailable_error' and err['code'] == prefix+'capacity_exhausted'
assert business['denied']['tenant'] == business['retry']['tenant'] == 'alpha'
assert business['stream']['tenant'] == 'beta'
assert read('denied.json') == read('retry.json') == dict(read('stream.json'),stream=False)
assert '17 + 25' in read('retry.json')['messages'][0]['content']
assert business['retry']['status'] == business['stream']['status'] == 200
assert business['retry']['content_type'].startswith('application/json')
assert business['stream']['content_type'].startswith('text/event-stream')
answer = read('retry.wire')
assert len(answer['choices']) == 1
assert answer['choices'][0]['message']['content'].strip() == '42'
assert answer['choices'][0]['finish_reason'] == 'stop'
rows = [line[6:] for line in decompress('stream.wire.gz').splitlines() if line.startswith(b'data: ')]
assert rows[-1] == b'[DONE]' and rows.count(b'[DONE]') == 1
chunks = [json.loads(row) for row in rows[:-1]]
assert len({chunk['id'] for chunk in chunks}) == 1 and chunks[0]['id'] != answer['id']
assert all(chunk['model'] == answer['model'] == read('retry.json')['model'] for chunk in chunks)
choices = [v for row in chunks for v in row['choices']]
assert ''.join(c['delta'].get('content') or '' for c in choices).strip() == '42'
assert [c['finish_reason'] for c in choices if c.get('finish_reason')] == ['stop']
model = (d/'model.log').read_text()
assert model.count('serving on port') == 1 and model.count('event=begin ') == 2
assert model.count('released=1 outcome=success') == 2
for rid in (answer['id'],chunks[0]['id']):
    assert f'id={rid} event=end' in model
assert model.count('shutdown complete (0 in-flight remaining)') == 1
print('PASS HTTP pressure, 8 fault cases, 4 lifecycle cases, 2 kernel refusals, existing connection, TLS JSON and SSE')
