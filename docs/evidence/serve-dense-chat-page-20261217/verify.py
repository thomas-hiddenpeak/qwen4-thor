"""Check memory admission, tenant isolation, and reuse of a stored history."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-creation-receipt-20261217'
INGRESS = HERE
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'chat_page_memory_exhausted'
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

    assert delta == {'src/server/chat_storage.cpp'}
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
    assert ingress == read('ingress.json.gz', PRIOR)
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
    assert set(build['test_sources']) == {'entry.cpp',
        'server_chat_storage_test.cpp',
        'object_store.cpp',
        'object_worker.cpp', 'object_retention.cpp', 'file_document_worker.cpp'}
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/(
            'tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h

    older = unit['prior']
    assert older['test_sources'] == build['test_sources']
    assert older['source_manifest'] == prior['source_manifest']
    assert older['linked'] == build['linked'] | {'libq4t_server.a': prior['server']}
    assert older['sha256'] != build['sha256']
    for record, stamp in ((older, prior), (build, new)):
        assert record['changed'] == {k: pair[1] for k, pair in stamp['changed'].items()}
    logs = unit['logs']
    case = 'chat_storage_charges_dense_message_trees_below_wire_threshold'
    assert '[FAIL] ' + case in logs['before.log']
    assert 'dense projection=0 status=200 checks=0 held=0' in logs['before.log']
    assert '1 tests, 0 passed, 1 failed, 0 skipped' in logs['before.log']
    assert case in unit['targets'] and len(set(unit['targets'])) == 15
    assert [line[7:] for line in logs['after.log'].splitlines()
            if line.startswith('[PASS] ')] == unit['targets']
    assert '15 tests, 15 passed, 0 failed, 0 skipped' in logs['after.log']
    for projection, size, held in ((0, 5252, 109363), (1, 7554, 363999)):
        prefix = f'dense projection={projection} '
        assert prefix + 'status=503 checks=1 held=0' in logs['after.log']
        assert prefix + f'wire={size} held={held}' in logs['after.log']
        assert size < 65536 < held
    audit = json.loads(logs['inventory.log'])
    assert audit['inventory_current'] and audit['mutation_checks'] == 41 and not audit['errors']
    assert not any('warning:' in log.lower() for log in logs.values())
    contract = read('docs/serve-input-semantics-v1.json', ROOT)
    assert contract['sources_sha256']['src/server/chat_storage.cpp'] == current['src/server/chat_storage.cpp']
    client = read('readback.json', HERE.parent / 'serve-chat-receipt-client-20261217')
    assert len(client['files']) == 8
    assert all(digest(ROOT/k) == h for k, h in client['files'].items())
    readers = read('readers.json')
    assert [r['reader'] for r in readers] == ['python', 'node-6.34.0', 'node-7.47.0']
    for reader in readers:
        assert reader['requests'] == ['denied', 'small', 'denied', 'small', 'next']
        assert reader['restored'] and reader['errors'] == [503, 503]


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
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 39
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
    assert log['no_kernel_pressure'] and log['rejection'] == CODE
    events = log['observations']
    assert [r['label'] for r in events] == [
        'baseline', 'loaded', 'limited', 'rejected', 'survived', 'complete']
    for r in events:
        assert r['ready'] == 200 and r['optional'] == 4096 * MIB and not r['body']
        assert r['events'] == events[0]['events'] and r['hard'] == 24576 * MIB
        assert r['headroom'] == r['limit'] - r['current']
        if r['label'] in ('limited', 'rejected', 'survived'):
            assert r['limit'] == events[2]['limit'] and 550 * MIB < r['headroom'] < r['optional']
        else:
            assert r['limit'] == 20480 * MIB
        owner, jobs = r['objects'], r['jobs']
        assert owner['state'] == 'ready' and owner['workers_started'] == 1
        assert owner['workers_reaped'] == owner['controller_failures'] == owner['controller_recoveries'] == 0
        assert jobs['owned'] == jobs['input_bytes'] == jobs['input_reserved_bytes'] == r['active'] == 0
    assert [r['generated'] for r in events] == [0, 3, 3, 3, 6, 9]
    assert len({r['prompt'] for r in events[1:4]}) == 1
    rows = log['requests']
    parsed = {k: json.loads(v) for k, v in wire.items()}
    created = parsed['create.wire']
    base = '/v1/chat/completions'
    path = base + '/' + created['id']
    full = path + '/messages?order=asc&limit=100'
    small, rest = (parsed[k + '.wire'] for k in ('small', 'next'))
    order = [('create', 200, base), ('baseline', 200, full), ('denied', 503, full),
             ('foreign', 404, full), ('small', 200, path + '/messages?order=asc&limit=1'), ('completion', 200, path),
             ('online', 200, base), ('retry', 200, full),
             ('next', 200, full + '&after=' + small['last_id']), ('followup', 200, base)]
    assert [(r['name'], r['status'], r['path']) for r in rows] == order
    expected = set()
    for r in rows:
        name = r['name']
        post = r['path'] == base
        assert r['method'] == ('POST' if post else 'GET')
        assert r['tenant'] == ('beta' if name in ('foreign', 'online') else 'alpha')
        assert r['bytes'] == (len(wire[name + '.json'].encode()) if post else 0)
        expected.add(name + '.wire')
        if post:
            expected.add(name + '.json')
            assert parsed[name + '.json']['store'] == (name == 'create')
    assert wire.keys() == expected
    for name, code in [('denied', CODE), ('foreign', 'object_not_found')]:
        result = parsed[name + '.wire']
        assert result.keys() == {'error'} and result['error']['code'] == code
        assert created['id'] not in wire[name + '.wire']
    assert wire['retry.wire'] == wire['baseline.wire'] and len(wire['retry.wire'].encode()) == 5532
    assert parsed['completion.wire']['choices'] == created['choices']
    assert parsed['completion.wire']['id'] == created['id']
    source = parsed['create.json']['messages']
    assert len(source) == 2 and len(source[1]['content']) == 175
    assert source[1]['content'] == [{'type': 'text', 'text': ' '}] * 174 + [
        {'type': 'text', 'text': 'What is 17 + 25? Reply with just the number.'}]
    assert small['has_more'] and not rest['has_more']
    assert small['data'] + rest['data'] == parsed['baseline.wire']['data']
    assert small['data'][0]['content'] == source[0]['content']
    assert rest['data'][0]['content_parts'] == source[1]['content']
    assert parsed['followup.json']['messages'][:3] == source + [dict(role='assistant', content='42')]
    assert log['answers'] == {'create': '42', 'online': '42', 'followup': '43'}
    assert len(trace) == 5 and 'shutdown complete (0 in-flight remaining)' in trace[3]
    for line, (name, answer) in zip(trace, log['answers'].items()):
        reply = parsed[name + '.wire']
        assert 'id=' + reply['id'] + ' ' in line and 'released=1 outcome=success' in line
        assert reply['choices'][0]['message']['content'].strip() == answer
        assert reply['choices'][0]['finish_reason'] == 'stop'
    cuda = json.loads(trace[-1].split('] ')[-1])
    assert cuda['event'] == 'server_destroyed' and cuda['enabled'] and not cuda['poisoned']
    assert cuda['scope'] == 'process_requested_cuda_bytes' and not cuda['physical_ram_limit']
    assert not any(cuda[k] for k in ('live_bytes', 'pending_bytes', 'unknown_bytes', 'charged_bytes'))


def controls(live, wire):
    mutations = [
        ('requests', 2, 'status', 200), ('requests', 3, 'tenant', 'alpha'),
        ('requests', 7, 'path', '/'), ('observations', 2, 'limit', 20480 * MIB),
        ('observations', 3, 'generated', 6), ('observations', 3, 'body', 1),
        ('observations', 4, 'ready', 503), ('observations', 5, 'optional', 0),
        ('wire', 'foreign.wire', None, wire['baseline.wire']),
        ('wire', 'denied.wire', None, wire['foreign.wire']),
        ('wire', 'retry.wire', None, wire['retry.wire'] + ' '),
        ('wire', 'followup.wire', None, wire['followup.wire'].replace('"43"', '"42"'))]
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
    lease(data)
    business(data['after'], wire)
    rejected = controls(data['after'], wire)
    print(f'L2 dense stored Chat pages, 15 native tests, 10 TLS requests, {rejected} negative controls')
