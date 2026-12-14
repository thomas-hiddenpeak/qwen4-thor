"""Verify admission, cleanup and pressure responses for isolated child processes."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(root))
from tools.ci.native_relink import check

parent = d.parent / 'serve-live-worker-memory-20261214'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


old, new = read(parent / 'native.json'), read('native.json')
direct = read('external.json')
assert check(old, new, read(parent / 'intermediates.json')) == direct
assert read('verified.json') == dict(rebuild_direct=direct, reuse_direct={}, files_verified=True)
assert len(direct) == 8 and old['retained'] == new['retained']
assert direct == [o for o in new['recompiled'] if not o.startswith('CMakeFiles/q4t_server.dir/')]
source_bytes = decompress('sources.json.gz')
assert hashlib.sha256(source_bytes).hexdigest() == new['candidate_sources_sha256']
previous, sources = json.loads(decompress(parent / 'sources.json.gz')), json.loads(source_bytes)
assert previous.keys() == sources.keys() and len(sources) == new['native_inputs'] == 1152
assert identity(sources) == new['candidate_protocol']
assert identity(previous) == new['prior_protocol']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert delta == new['changed']
assert len(delta) == 5
assert all(hashlib.sha256((root / k).read_bytes()).hexdigest() == v[1] for k,v in delta.items())
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
affected = {k:v for k,v in delta.items() if k in semantics}
assert len(affected) == 3 and read('semantics.json') == affected
assert all(semantics[k] == sources[k] for k in affected)
assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
pins = read('intermediates.json')
log = (d / 'build.log').read_text()
compiled = sorted(x.split()[1] for x in log.splitlines() if x.startswith('compiled '))
assert 'warning:' not in log and 'error:' not in log
startup = 'CMakeFiles/q4t_startup_plan.dir/src/runtime/startup_plan.cpp.o'
assert pins[startup] == pins['parent-startup.o']
assert 'startup plan unchanged ' + pins[startup] in log
compiled.remove(startup)
assert len(compiled) == 362 and compiled == new['recompiled'] and set(compiled) <= pins.keys()
assert (pins['q4t'], pins['q4t-ingress'], pins['libq4t_server.a']) == (
    new['candidate_engine'], new['ingress'], new['lib'])
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 69 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


assert '26 tests, 26 passed, 0 failed, 0 skipped' in (d / 'unit.log').read_text()
assert '[PASS] pdf_no_worker_headroom_is_retryable_service_capacity' in (d/'pdf.log').read_text()
assert '1 tests, 1 passed, 0 failed, 0 skipped' in (d/'pdf.log').read_text()
assert 'Ran 1 test' in (d/'memory.log').read_text() and (d/'memory.log').read_text().strip().endswith('OK')
workers = read(parent / 'workers.json')['binaries']
assert workers == {k:pins[k] for k in workers}
prior = d.parent / 'serve-memory-observation-20261214'
structured = read('structured.json')
assert structured['response_format']['json_schema']['strict'] is True
assert structured['response_format']['json_schema']['schema'] == dict(
    type='object',properties={'answer':{'type':'integer'}},required=['answer'],additionalProperties=False)
assert read('embedding.json') == read(prior / 'embedding.json')
assert (d/'recovered.wire').read_bytes() == (prior/'answer.wire').read_bytes()
assert read('business.json')['quality'] == read(prior/'business.json')['quality']
assert '17 + 25' in read('plain.json')['messages'][0]['content']
plain = read('plain.wire')['choices'][0]
assert plain['finish_reason'] == 'stop' and plain['message']['content'].strip() == '42'
assert read('denied.wire')['error']['code'] == 'constraint_resource_exhausted'
assert "assert row['started']==row['reaped']==row['refused']==1" in (d/'first.log').read_text()
assert 'AssertionError' in (d/'first.log').read_text()
pids, domains = set(), set()
for prefix in ('first-', ''):
    def load(name):
        return read(prefix+name)
    result, business = load('result.json'), load('business.json')
    lease = load('lease.json')
    assert lease['status'] == ('COMMAND_FAILED' if prefix else 'COMPLETED')
    assert lease['child_returncode'] == int(bool(prefix))
    assert lease['nvml_session']['status'] == 'OK' and lease['nvml_session']['worker_reaped']
    events = [json.loads(line) for line in decompress(prefix+'events.jsonl.gz').splitlines()]
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 380
    samples = [json.loads(line) for line in decompress(prefix+'nvml-queries.jsonl.gz').splitlines()]
    assert len(samples) == lease['nvml_session']['completed_queries'] == (38 if prefix else 44)
    assert all(r['status'] == 'OK' for r in samples)
    assert {p for r in samples for p in r['pids']} == {result['pid']}
    domain, cleanup = load('domain.json'), load('cleanup.json')
    assert cleanup == dict(domain=domain['domain_id'], removed=True, child=int(bool(prefix)))
    assert not domain['policy']['physical_ram_limit']
    domains.add(domain['domain_id'])
    assert result['starts'] == 1 and result['model_exit'] == 0
    assert result['engine'] == new['candidate_engine'] and result['ingress'] == new['ingress']
    assert result['protocol'] == new['candidate_protocol'] and result['worker_sha256'] == workers
    assert result['registered_revision'] == 782 and result['registered_engine'] == new['registered_782']
    assert result['protected_unchanged'] and len(result['protected']) == 13
    assert result['ports_free'] and result['protected'] == read(parent/'after-result.json')['protected']
    assert business['model_pid'] == result['pid'] and business['ingress_pid'] > 0
    pids.add(result['pid'])
    assert business['retry'] == 200 and business['weights'] == 503
    assert load('weights.wire')['error']['code'] == 'embedding_resource_exhausted'
    states = business['embedding_health']
    assert states['initial']['state'] == 'configured' and not states['initial']['load_attempts']
    limited = states['limited']
    assert limited['state'] == 'degraded' and not limited['core_readiness_dependency']
    assert limited['load_failures'] == 1 and limited['load_attempts'] == limited['device_bytes'] == 0
    choice = load('retry.wire')['choices'][0]
    assert choice['finish_reason'] == 'stop' and json.loads(choice['message']['content']) == {'answer':42}
    log = (d/(prefix+'lifecycle.log')).read_text()
    assert 'grammar worker reaped=1 ' in log and load('retry.wire')['id'] in log
    observations = business['observations']
    assert all(o['ready']==200 and not any(o['events'].values()) and 'oom_kill' in o['events']
               for o in observations)
    obs = {o['label']:o for o in observations}
    assert obs['limited']['headroom'] < 2 << 30
    assert obs['ready']['limit'] == obs['restored']['limit'] == 24 << 30
    assert obs['ready']['optional'] == obs['survived']['optional'] == 4 << 30
    assert obs['survived']['started'] == obs['survived']['active'] == 0
    if prefix:
        assert result['status'] == 'INCOMPLETE' and 'status' not in business
        assert business['denied'] == 503 and business['plain'] == dict(answer='42',status=200,tenant='alpha')
        assert obs['denied']['refused'] == 1 and not obs['denied']['started'] and not obs['denied']['active']
        assert observations[-1]['label']=='structured' and observations[-1]['optional']==6 << 30
        assert observations[-1]['started'] == observations[-1]['active'] == 1
        assert observations[-1]['reaped'] == 0
    else:
        assert business['status'] == result['status'] == 'PASS' and result['business'] == business
        assert business['no_kernel_pressure'] and business['recovered'] == 200
        assert states['final']['state'] == 'ready' and states['final']['load_attempts']==2
        assert states['final']['load_failures']==1
        assert obs['complete']['optional'] == 4 << 30 and not obs['complete']['active']
        assert obs['complete']['started'] == obs['complete']['reaped'] == 1
assert len(domains) == len(pids) == 2
print('Verified 12 domains, PDF, initial early observation, pressure, strict JSON and vector recovery.')
