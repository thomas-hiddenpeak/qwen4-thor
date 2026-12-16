"""Verify parser workspace estimates, pressure refusals and recovery by key."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-dense-chat-page-20261217'
INGRESS = HERE
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'body_capacity_exhausted'
MIB = 1024**2


def read(name, root=HERE):
    data = (root/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sources(data):
    prior = read('native.json', PRIOR)
    new = read('native.json')
    before = read('sources.json.gz', PRIOR)
    current = read('sources.json.gz')
    assert set(before) == set(current) and len(current) == 1156
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}

    assert delta == {'src/server/http_request.cpp'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 451 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 443
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz', INGRESS)
    previous = read('ingress.json.gz', PRIOR)
    assert ingress['binary'] != previous['binary']
    assert [k for k,r in ingress['objects'].items() if r != previous['objects'][k]] == [
        'CMakeFiles/q4t_ingress.dir/src/server/http_request.cpp.o']
    assert len(ingress['objects']) == 22 and ingress['binary'] != ingress['prior']
    sources = {}
    for record in ingress['objects'].values():
        for key, h in record['inputs'].items():
            assert digest(ROOT/key) == h
            sources[key] = h
    assert len(sources) == 91 and 'src/service/ingress_main.cpp' in sources
    assert sources['src/server/http_request.cpp'] == current['src/server/http_request.cpp']
    registered = read('issued.json', ISSUED)['publication']
    assert registered['publication_revision'] == 792 and registered['desired'] == 'STOPPED'
    assert ingress['prior'] == read('registration/packages.json', ISSUED)['primary']['ingress_sha256']
    run = data['after']
    assert run['engine'] == new['engine'] and run['protocol'] == new['protocol']
    assert run['registered_engine'] == registered['engine'] == new['prior']
    assert run['manifest'] == registered['primary'] and run['ingress'] == ingress['binary']
    linked = read('primary-linked.json', ISSUED)['libraries']
    build = unit['build']
    assert build['inputs'] == 1156 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    assert set(build['test_sources']) == {'entry.cpp', 'server_http_request_test.cpp',
        'server_http_body_stream_test.cpp', 'server_responses_websocket_test.cpp'}
    for name, h in build['test_sources'].items():
        assert digest((HERE if name == 'entry.cpp' else ROOT/'tests')/name) == h
    old, trial = unit['prior'], unit['trial']
    assert old['test_sources'] == trial['test_sources'] == {'probe.cpp': digest(HERE/'probe.cpp')}
    assert old['source_manifest'] == prior['source_manifest']
    assert trial['source_manifest'] == new['source_manifest']
    assert old['linked'] == trial['linked'] | {'libq4t_server.a': prior['server']}
    assert trial['linked'] == build['linked'] and trial['sha256'] != old['sha256']
    for record, stamp in ((old, prior), (trial, new), (build, new)):
        assert record['changed'] == {k: pair[1] for k, pair in stamp['changed'].items()}
    logs = unit['logs']
    assert len(set(unit['targets'])) == 46
    assert {'http_small_json_exemption_accounts_for_expansion_and_frame_copy',
            'http_dense_small_json_shares_live_workspace_and_releases_on_exit',
            'responses_websocket_pressure_before_parse_and_at_dequeue'} <= set(unit['targets'])
    assert [line[7:] for line in logs['after.log'].splitlines()
            if line.startswith('[PASS] ')] == unit['targets']
    assert '46 tests, 46 passed, 0 failed, 0 skipped' in logs['after.log']
    audit = json.loads(logs['surface.log'])
    assert audit['inventory_current'] and audit['mutation_checks'] == 41 and not audit['errors']
    assert not any('warning:' in log.lower() for log in logs.values())
    contract = read('docs/serve-input-semantics-v1.json', ROOT)
    assert contract['sources_sha256']['src/server/http_request.cpp'] == current['src/server/http_request.cpp']


def probes():
    for phase in ('before', 'after'):
        rows = [json.loads(s) for s in (HERE/(phase+'.jsonl')).read_text().splitlines()]
        assert len(rows) == 6
        for i, row in enumerate(rows):
            case = i // 2
            capacity = i % 2 * 32 * MIB
            requested = [0, 5303980, 16516724][case] if phase == 'after' else 0
            passed = requested <= capacity
            assert row['endpoint'] == ('/v1/embeddings' if case == 2 else '/v1/chat/completions')
            assert row['local'] == [65535, 54089, 64037][case]
            assert row['available'] == capacity and row['observed_peak'] == requested
            assert row['shared'] == (requested if passed else 0)
            assert row['parsed'] is passed and row['receive'] == (200 if passed else 503)
            assert row['code'] == ('' if passed else CODE)
            assert row['dom_min_bytes'] == ([65972, 709472, 3146368][case] if passed else 0)


def lease(data):
    row, thor = read('lease.json'), read('thor.json')
    nvml = row['nvml_session']
    events, queries, live = (data[k] for k in ('events', 'queries', 'after'))
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['lease_inherited_by_child'] and row['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == thor['seconds'] < 300
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 40
    assert {q['status'] for q in queries} == {'OK'}
    assert {tuple(q['pids']) for q in queries} == {(), (live['pid'],)}
    assert live['starts'] == 1 and thor['revision'] == live['registered_revision'] == 792
    assert thor['registered_state'] == 'STOPPED'
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    cleanup = thor['cleanup']['after']
    assert thor['lease_released'] and cleanup['removed'] and cleanup['child'] == 0
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live, wire):
    log, trace = live['business'], live['trace']
    assert log['status'] == 'PASS' and log['model_pid'] == live['pid']
    assert log['no_kernel_pressure']
    events = log['observations']
    assert [r['label'] for r in events] == [
        'baseline', 'saved', 'limited', 'guarded', 'survived', 'checked', 'complete']
    for r in events:
        assert r['ready'] == 200 and r['optional'] == 4096 * MIB and not r['body']
        assert r['events'] == events[0]['events'] and r['hard'] == 24576 * MIB
        assert r['headroom'] == r['limit'] - r['current']
        if r['label'] in ('limited', 'guarded', 'survived'):
            assert r['limit'] == events[2]['limit'] and 550 * MIB < r['headroom'] < r['optional']
        else:
            assert r['limit'] == 20480 * MIB
        owner, jobs = r['objects'], r['jobs']
        assert owner['state'] == 'ready' and owner['workers_started'] == 1
        assert owner['workers_reaped'] == owner['controller_failures'] == owner['controller_recoveries'] == 0
        assert jobs['owned'] == jobs['input_bytes'] == jobs['input_reserved_bytes'] == r['active'] == 0
    assert [r['generated'] for r in events] == [0, 3, 3, 3, 6, 6, 9]
    assert [r['prompt'] for r in events] == [0, 85, 85, 85, 170, 170, 255]
    rows = log['requests']
    expected = [('create', 200, 'dense-first'), ('denied-lookup', 503, 'dense-first'),
                ('denied-create', 503, 'dense-second'), ('online', 200, None),
                ('replay', 200, 'dense-first'), ('unclaimed', 409, 'dense-second'),
                ('retry', 200, 'dense-second')]
    assert [(r['name'], r['status'], r['key']) for r in rows] == expected
    assert len(wire) == 14
    parsed = {k: json.loads(v) for k, v in wire.items()}
    for r in rows:
        name = r['name']
        assert r['tenant'] == ('beta' if name == 'online' else 'alpha')
        assert r['chunked'] is (name in ('denied-create', 'retry'))
        assert r['bytes'] == len(wire[name+'.json'].encode()) <= 65536
        if r['status'] == 503:
            err = parsed[name+'.wire']['error']
            assert err['code'] == CODE and err['param'] == 'body'
    assert wire['create.json'] == wire['denied-create.json'] == wire['retry.json']
    assert wire['denied-lookup.json'] == wire['replay.json'] == wire['unclaimed.json']
    assert parsed['replay.json'] == dict(parsed['create.json'], q4t_replay_only=True)
    assert len(wire['online.json']) == 65536 and not parsed['online.json']['store']
    source = parsed['create.json']
    assert source['store'] and not source['stream'] and len(source['messages']) == 1
    parts = source['messages'][0]['content']
    assert parts[:-1] == [dict(type='text', text=' ')] * 2000
    assert parts[-1]['text'] == parsed['online.json']['messages'][0]['content']
    assert parsed['unclaimed.wire']['error']['code'] == 'stored_write_outcome_unknown'
    for k in ('id', 'choices'):
        assert parsed['create.wire'][k] == parsed['replay.wire'][k]
    assert len({parsed[k+'.wire']['id'] for k in ('create','online','retry')}) == 3
    assert log['answers'] == {k:'42' for k in ('create','online','replay','retry')}
    assert len(trace) == 5 and 'shutdown complete (0 in-flight remaining)' in trace[3]
    for line, name in zip(trace, ('create','online','retry')):
        reply = parsed[name + '.wire']
        assert 'id=' + reply['id'] + ' ' in line and 'released=1 outcome=success' in line
        assert reply['choices'][0]['message']['content'].strip() == '42'
        assert reply['choices'][0]['finish_reason'] == 'stop'
    cuda = json.loads(trace[-1].split('] ')[-1])
    assert cuda['event'] == 'server_destroyed' and cuda['enabled'] and not cuda['poisoned']
    assert cuda['scope'] == 'process_requested_cuda_bytes' and not cuda['physical_ram_limit']
    assert not any(cuda[k] for k in ('live_bytes', 'pending_bytes', 'unknown_bytes', 'charged_bytes'))


def controls(live, wire):
    mutations = [
        ('requests', 1, 'status', 200), ('requests', 3, 'tenant', 'alpha'),
        ('requests', 2, 'chunked', False), ('observations', 2, 'limit', 20480 * MIB),
        ('observations', 3, 'generated', 6), ('observations', 3, 'body', 1),
        ('observations', 4, 'ready', 503), ('observations', 5, 'optional', 0),
        ('wire', 'unclaimed.wire', None, wire['denied-create.wire']),
        ('wire', 'denied-lookup.wire', None, wire['unclaimed.wire']),
        ('wire', 'retry.json', None, wire['retry.json'] + ' '),
        ('wire', 'replay.wire', None, wire['retry.wire'])]
    for field, row, key, value in mutations:
        result, content = deepcopy(live), wire.copy()
        if field == 'wire':
            content[row] = value
        else:
            result['business'][field][row][key] = value
        try:
            business(result, content)
        except AssertionError:
            continue
        raise AssertionError((field, row, key))
    return len(mutations)


if __name__ == '__main__':
    data, wire = read('observation.json.gz'), read('wire.json.gz')
    sources(data)
    probes()
    lease(data)
    business(data['after'], wire)
    rejected = controls(data['after'], wire)
    print(f'L2 dense JSON admission, 46 native tests, 7 TLS requests, {rejected} negative controls')
