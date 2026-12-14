"""Check the application relay, TLS framing, aborted upload and same-process recovery."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check
from tools.serve_reliability.ingress_body import verify, SIZE

parent = d.parent / 'serve-body-headroom-20261214'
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
credential = json.loads(decompress(d.parent / 'serve-credential-param-20261214/sources.json.gz'))
assert len(delta) == 8 and len(previous) == len(credential)
assert sorted(k for k,v in sources.items() if credential[k] != v) == [
    'include/q4t/server/http_request.h', 'src/server/client_request.cpp', 'src/server/http_request.cpp']
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
updated = read('semantics.json')
assert updated == {k: v for k, v in delta.items() if credential[k] != v[1]} | {
    'src/service/ingress_main.cpp': [updated['src/service/ingress_main.cpp'][0], new['gateway_source']]}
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
assert len(compiled) == 230 and compiled == graph['affected'] == new['recompiled']
assert set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 89 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert compiled_in('unit-build.log') == []
units = (d / 'unit.log').read_text()
assert '51 tests, 51 passed, 0 failed, 0 skipped' in units
assert units.count('[PASS] http_application_relay_') == 2
http = (d / 'http.log').read_text()
assert http.rstrip().endswith('OK') and http.count(' ... ok') == 6
assert 'test_buffered_upload_relays_only_a_final_upstream_error' in http
assert 'test_large_inline_request_and_response_preserve_exact_bytes' in http
baseline, candidate = read('baseline.json'), read('candidate.json')
verify(baseline, True)
verify(candidate)
assert baseline['ingress'] == old['ingress'] != new['ingress'] == candidate['ingress']
assert baseline['paused']['VmRSS'] - baseline['before']['VmRSS'] >= SIZE // 2
assert candidate['paused']['VmRSS'] - candidate['before']['VmRSS'] < SIZE // 2
assert baseline['calls'][0]['sha256'] == candidate['calls'][0]['sha256']
previous_run = parent
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 480
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 46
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
    'ready', 'limited', 'rejected', 'survived', 'restored', 'receiving', 'held', 'aborted', 'fixed', 'complete']
base = 4 << 30
for r in rows:
    held = r['label'] in ('receiving', 'held')
    assert r['ready'] == 200 and r['hard'] == 24 << 30
    assert r['headroom'] == r['limit'] - r['current'] > 0
    assert r['body'] == (524288 if held else 0)
    assert r['optional'] == base + ((1 << 20) if held else 0)
    assert not any(r['events'].values()) and not r['active']
    if r['label'] in ('limited', 'rejected', 'survived'):
        assert r['limit'] == rows[1]['limit'] and r['headroom'] < base
    else:
        assert r['limit'] == 20 << 30 and r['headroom'] > base + (513 << 20)
assert business['denied'] == dict(status=503,tenant='alpha',bytes=65537,chunked=False)
assert business['small'] == dict(status=200,tenant='beta',bytes=65536,chunked=False)
assert business['retry'] == dict(status=200,tenant='alpha',bytes=65537,chunked=False)
assert business['partial'] == dict(declared=524288,sent=196608)
assert business['segmented'] == dict(status=200,tenant='beta',bytes=197385,chunked=True)
error = read('denied.wire')['error']
assert error['code'] == 'body_capacity_exhausted' and error['param'] == 'body'
assert error['type'] == 'service_unavailable_error'
prompt = read('prompt.json')
assert '17 + 25' in prompt['messages'][0]['content'] and prompt['temperature'] == 0
assert len((d / 'prompt.json').read_bytes()) < 65536
model = (d / 'model.log').read_text()
assert model.count('serving on port') == 1 and model.count('event=begin ') == 3
assert model.count('released=1 outcome=success') == 3
assert model.count('reason=body_capacity status=503') == 1
assert model.count('reason=body_eof status=400') == 1
answers = [read(k+'.wire') for k in ('small', 'retry', 'segmented')]
assert len({v['id'] for v in answers}) == 3
for reply in answers:
    assert f"id={reply['id']} event=end" in model
    assert reply['model'] == prompt['model']
    choice, = reply['choices']
    assert choice['finish_reason'] == 'stop' and choice['message']['content'].strip() == '42'
assert model.count('shutdown complete (0 in-flight remaining)') == 1
print('Verified 51 host cases, 6 gateway regressions, TLS relay, partial EOF and three Chat answers.')
