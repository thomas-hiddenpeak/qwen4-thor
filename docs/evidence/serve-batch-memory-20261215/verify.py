"""Check Batch memory accounting, durable readback, native TLS and cleanup."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check


parent = d.parent / 'serve-json-admission-20261215'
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
assert len(required) == 6 and 'CMakeFiles/q4t_ingress.dir/src/service/ingress_main.cpp.o' in required
assert new['gateway_source'] == hashlib.sha256((root / 'src/service/ingress_main.cpp').read_bytes()).hexdigest()
assert new['previous_archive'] == old['lib'] and new['prior'] == old['candidate_engine']
assert read('verified.json') == dict(rebuild_direct=required, reuse_direct={}, files_verified=True)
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
    'include/q4t/server/batch_execution.h','include/q4t/server/batch_input.h',
    'include/q4t/server/http_request.h','src/server/batch_execution.cpp',
    'src/server/batch_input.cpp','src/server/batch_results.cpp',
    'src/server/chat_metrics.cpp','src/server/chat_responses.cpp','src/server/http_request.cpp'}
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert len(updated) == 7 and updated == {k:v for k,v in delta.items() if k in semantics}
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
assert len(compiled) == 134 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 95 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert compiled_in('unit-build.log') == []
for record, names, count in [('unit.log', 'selected.txt', 33), ('jsonl.log', 'jsonl-selected.txt', 12)]:
    selection = (d / names).read_text().splitlines()
    log = (d / record).read_text()
    assert len(set(selection)) == count
    assert f'{count} tests, {count} passed, 0 failed, 0 skipped' in log
    assert all(log.count('[PASS] '+v+'\n') == 1 for v in selection)
assert 'ObjectWorkerEntryForTesting' in (d / 'unit-no-fixture-flags.log').read_text()
restore = (d / 'restore.log').read_text()
for limit in (0, 1048576):
    assert f'headroom={limit} status=503 code=batch_input_memory_exhausted held=0' in restore
assert 'restored=120107 held=1535612' in restore
assert '1 tests, 1 passed, 0 failed, 0 skipped' in restore
for label, native in [('before', old), ('after', new)]:
    log = (d / ('probe-' + label + '.log')).read_text()
    name, library, executable, source = log.strip().splitlines()[-1].split()
    assert name == label and library == native['lib'] and len(executable) == 64
    assert source == hashlib.sha256((d / 'probe.cpp').read_bytes()).hexdigest()
    assert 'warning:' not in log and 'error:' not in log
    rows = [json.loads(line) for line in (d / (label + '.jsonl')).read_text().splitlines()]
    assert [r['available_mib'] for r in rows] == [0, 4, 96]
    for row in rows:
        denied = label == 'after' and row['available_mib'] < 96
        assert row['wire'] == 256111 and row['accepted'] == (not denied)
        assert row['code'] == ('batch_input_memory_exhausted' if denied else '')
        assert row['released'] == 0 and row['checked'] == row['staged']
        assert row['minimum'] == (0 if denied else 12582912)
        if label == 'before':
            assert row['checked'] == row['peak'] == 0
        elif denied:
            assert row['checked'] == 0 and row['peak'] > row['available_mib'] << 20
        else:
            assert row['minimum'] < row['peak'] == row['checked'] <= 96 << 20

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
assert business['events']['before'] == business['events']['after'] and business['ready'] == 200
assert all(not int(v) for v in business['events']['after'].values())
assert [v['label'] for v in business['calls']] == ['upload','create','result','output','online']
assert [v['tenant'] for v in business['calls']] == ['alpha']*4+['beta']
assert all(v['status'] == 200 for v in business['calls'])
assert business['final_jobs']['state'] == 'ready'
assert not any(business['final_jobs'][k] for k in ('owned','active','reserved_result_bytes','errors'))
wire = decompress('input.jsonl.gz')
line = json.loads(wire)
assert wire.endswith(b'\r\n') and wire.count(b'\n') == 1
assert line['url'] == '/v1/chat/completions' and line['method'] == 'POST'
assert line['body']['messages'][0]['content'].startswith(' '*70000 + 'What is 17 + 25?')
length = len(json.dumps(line['body'], separators=(',', ':')).encode())
assert business['body_bytes'] == length == 70222
start, final = business['initial'], business['final']
assert start['body'] == final['body'] == start['reserved'] == final['reserved'] == 0
assert start['shared'] == final['shared'] == (4 << 30)
assert any(v['body'] == length and v['shared'] - start['shared'] == 2685684 and v['reserved'] > 0
           for v in business['samples'])
created, batch = read('create.wire'), read('result.wire')
assert created['input_file_id'] == batch['input_file_id'] == read('upload.wire')['id']
assert created['id'] == batch['id'] and created['status'] == 'validating'
assert batch['status'] == 'completed' and batch['request_counts'] == dict(total=1, completed=1, failed=0)
output = read('output.wire')
assert output['custom_id'] == line['custom_id'] and output['response']['status_code'] == 200
answer, online = output['response']['body'], read('online.wire')
assert final['online'] - start['online'] == online['usage']['total_tokens'] == 88
assert final['settled'] - start['settled'] == batch['usage']['total_tokens'] == answer['usage']['total_tokens'] == 88
assert start['batch_online'] == final['batch_online'] == 0
model = (d / 'model.log').read_text()
assert model.count('serving on port') == 1 and model.count('event=begin ') == 2
assert model.count('released=1 outcome=success') == 2
assert answer['id'] != online['id'] and output['response']['request_id'] in model
for reply in (answer, online):
    assert f"id={reply['id']} event=end" in model and reply['model'] == line['body']['model']
    choice = reply['choices'][0]
    assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
assert model.count('shutdown complete (0 in-flight remaining)') == 1
print('Batch admission: 46 focused cases, durable row, 1 start, 2 answers, independent usage, cleanup')
