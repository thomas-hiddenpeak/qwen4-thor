"""Verify the input deltas and the isolated Thor TLS run with only memory.high reduced."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-worker-inheritance-20261214'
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
runtime = read('runtime.json')
assert runtime == new['runtime_rebuild']
assert runtime['parent'] == old['retained']['libq4t_runtime.a']
assert {**new['retained'], 'libq4t_runtime.a': runtime['parent']} == old['retained']
assert read('verified.json') == dict(rebuild_direct=[], reuse_direct={}, files_verified=True)
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert list(delta) == ['src/runtime/system_memory.cpp']
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
affected = {k:v for k,v in delta.items() if k in semantics}
assert len(affected) == 1 and read('semantics.json') == affected
assert all(semantics[k] == sources[k] for k in affected)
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


assert pins['libq4t_runtime.a'] == runtime['candidate']
assert pins['CMakeFiles/q4t_runtime.dir/src/runtime/system_memory.cpp.o'] == runtime['built_member']
assert '7 tests, 5 passed, 2 failed, 0 skipped' in (d / 'before.log').read_text()
assert '7 tests, 7 passed, 0 failed, 0 skipped' in (d / 'after.log').read_text()
assert 'Ran 11 tests' in (d / 'relink.log').read_text() and (d / 'relink.log').read_text().strip().endswith('OK')
assert 'Invalid or overlapping' in (d / 'link-before.log').read_text()
assert 'Direct link inputs changed' in (d / 'link-member-before.log').read_text()

previous_run = d.parent / 'serve-isolated-worker-memory-20261214'
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
events = [json.loads(line) for line in decompress('events.jsonl.gz').splitlines()]
assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 380
samples = [json.loads(line) for line in decompress('nvml-queries.jsonl.gz').splitlines()]
assert len(samples) == lease['nvml_session']['completed_queries'] == 43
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
assert business['no_kernel_pressure'] and business['plain'] == dict(status=200, answer='42', tenant='alpha')
assert business['denied'] == business['weights'] == 503
assert read('denied.wire')['error']['code'] == 'constraint_resource_exhausted'
assert read('weights.wire')['error']['code'] == 'embedding_resource_exhausted'
assert business['retry'] == business['recovered'] == 200
assert read('structured.json')['response_format']['json_schema']['strict']
assert '17 + 25' in read('plain.json')['messages'][0]['content']
for tag in ('plain', 'retry'):
    choice = read(tag + '.wire')['choices'][0]
    assert choice['finish_reason'] == 'stop'
    assert json.loads(choice['message']['content']) == (42 if tag == 'plain' else {'answer': 42})
health = business['embedding_health']
assert health['initial']['state'] == 'configured' and not health['initial']['load_attempts']
assert health['limited']['state'] == 'degraded' and not health['limited']['core_readiness_dependency']
assert health['limited']['load_attempts'] == health['limited']['device_bytes'] == 0
assert health['final']['state'] == 'ready' and health['final']['device_bytes'] > 0
assert read('embedding.json') == read(previous_run / 'embedding.json')
assert (d / 'recovered.wire').read_bytes() == (previous_run / 'recovered.wire').read_bytes()
assert business['quality'] == read(previous_run / 'business.json')['quality']
rows = business['observations']
assert all(o['ready'] == 200 and not any(o['events'].values()) and 'high' in o['events']
           and o['hard'] == 24 << 30 and o['current'] + o['headroom'] == o['limit'] for o in rows)
obs = {o['label']: o for o in rows}
assert obs['ready']['limit'] == obs['restored']['limit'] == obs['complete']['limit'] == 20 << 30
for label in ('limited', 'denied', 'survived'):
    row = obs[label]
    assert row['hard'] - row['current'] > 8 << 30 and 0 < row['headroom'] < 2 << 30
    assert row['started'] == row['active'] == 0
assert obs['denied']['refused'] == 1
end = obs['complete']
assert end['optional'] == obs['ready']['optional']
assert end['started'] == end['reaped'] == end['refused'] == 1 and not end['active']
log = (d / 'lifecycle.log').read_text()
assert log.count('event=end') == 5 and log.count('outcome=success') == 3
assert log.count('grammar worker reaped=1') == 1 and 'shutdown complete (0 in-flight remaining)' in log
print('Verified runtime and protocol changes, five TLS responses, cgroup counters and service cleanup.')
