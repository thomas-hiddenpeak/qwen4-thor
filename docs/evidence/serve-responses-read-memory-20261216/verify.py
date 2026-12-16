"""Check the archived projection, pressure, continuation and cleanup offline."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
import runpy
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

BASE = HERE.parent / 'serve-storage-guard-release-20261216'
CODE = 'response_read_memory_exhausted'
MIB = 1 << 20


def read(file, directory=HERE):
    data = (directory / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith('.gz') else data)


def sha(data):
    return sha256(data).hexdigest()


def builds(thor, live):
    publication = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    registered = read('registered.json.gz')
    assert publication['publication_revision'] == thor['revision'] == live['registered_revision'] == 792
    assert publication['desired'] == thor['registered_state'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        host = thor['roles'][role]
        inc = read(role + '-incremental.json', BASE)
        assert host['manifest'] == publication[role] == packages[role]['manifest_sha256']
        assert host['engine'] == packages[role]['binary'] == inc['engine']
        assert host['protocol'] == packages[role]['protocol'] == inc['after']
        assert host['sources'] == inc['source_manifest'] == sha(registered[role].encode())
    assert live['registered_engine'] == publication['engine']
    assert live['ingress'] == packages['primary']['ingress_sha256']
    assert live['manifest'] == publication['primary']
    linked = read('primary-linked.json', BASE)
    native = read('native.json')
    changed = {'include/q4t/server/' + p + '.h' for p in ['conversation_state', 'responses_api']}
    changed |= {'src/server/' + p + '.cpp' for p in ['responses_state', 'conversation_state', 'responses_api']}
    assert set(native['changed']) == changed
    base = json.loads(registered['primary'])
    for k, (old, new) in native['changed'].items():
        assert old == base[k] and sha((ROOT / k).read_bytes()) == new != old
    assert native['sources'] == len(base) == 1152
    assert native['source_manifest'] == sha(gzip.decompress((HERE / 'sources.json.gz').read_bytes()))
    assert read('sources.json.gz') == base | {k: v[1] for k, v in native['changed'].items()}
    assert native['prior'] == live['registered_engine'] != live['engine'] == native['engine']
    assert native['protocol'] == live['protocol'] != native['prior_protocol']
    assert native['prior_protocol'] == packages['primary']['protocol']
    unit = read('unit.json.gz')
    deps = unit['deps']
    assert deps['checked'] == 631 and set(deps['source']) == native['objects'].keys()
    assert len(deps['source']) == 40 and set(deps['depfiles']) <= set(deps['source'])
    assert native['prior_server'] == linked['libraries']['libq4t_server.a']
    for key in changed:
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in native['objects']
    for tag, case in unit['builds'].items():
        prior = tag == 'before'
        assert case['previous'] == native['prior']
        assert case['source_manifest'] == thor['roles']['primary']['sources']
        assert case['linked'] == linked['libraries'] | {
            'libq4t_server.a': native['prior_server'] if prior else native['server']}
        test = 'poll.cpp' if tag == 'poll' else 'probe.cpp'
        assert case['test_sources'][test] == sha((HERE / test).read_bytes())
        assert case['test_sources']['entry.cpp'] == sha(unit['code']['entry.cpp'].encode())
        assert case['changed'] == ({} if prior else {k: pair[1] for k, pair in native['changed'].items()})
    logs = unit['logs']
    assert 'record=43105 live=15984' in logs['before.log'] and 'record=43105 live=15984' in logs['after.log']
    assert '[FAIL] projected_read_pressure' in logs['before.log']
    assert logs['before.log'].count('status=200 code= queries=0') == 4
    assert '[PASS] projected_read_pressure' in logs['after.log']
    assert logs['after.log'].count('status=503 code=' + CODE + ' queries=1 bytes=0') == 3
    assert 'encoded=303 tree=2324 status=200 code= queries=0' in logs['after.log']
    assert '[PASS] responses_read_holds_write_then_releases_before_next_poll' in logs['poll.log']
    assert 'error=' + CODE in logs['poll.log'] and logs['poll.log'].count(' released=0 ') == 3
    assert 'before=2147483648 now=2147483648' in logs['poll.log']
    assert '54 tests, 54 passed, 0 failed, 0 skipped' in logs['unit.log']
    selected = unit['selected_terminal_transcript']
    assert '4 tests, 4 passed, 0 failed, 0 skipped' in selected
    assert len(logs['list'].splitlines()) == 59
    for test in logs['list'].splitlines():
        assert '[PASS] ' + test in logs['unit.log'] + selected + logs['after.log']
    assert json.loads(logs['inventory.log'])['errors'] == []
    assert sha(unit['fixture'].encode()) == read('observation.json.gz')['plan']['fixture']


def lease(thor, data):
    row = read('lease.json')
    nvml = row['nvml_session']
    events, queries, plan, live = (data[k] for k in ('events', 'queries', 'plan', 'result'))
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['lease_inherited_by_child'] and row['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == thor['seconds'] < plan['seconds_limit'] == 600
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 36
    assert {q['status'] for q in queries} == {'OK'}
    assert {tuple(q['pids']) for q in queries} == {(), (live['pid'],)}
    assert plan['engine'] == live['engine'] and plan['model_starts'] == live['starts'] == 1
    assert plan['requests'] == 14 and plan['generations'] == 3
    assert plan['drivers'] == {k: sha((HERE / k).read_bytes()) for k in ['business.py', 'device.py']}
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    assert thor['lease_released'] and thor['domain']['removed'] and not thor['domain']['child']
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live, snapshot):
    log, trace, wire = live['business'], snapshot['trace'], snapshot['wire']
    assert log['status'] == 'PASS' and log['model_pid'] == live['pid']
    assert log['no_kernel_pressure']
    events = log['observations']
    assert [r['label'] for r in events] == ['baseline', 'loaded', 'limited', 'rejected', 'survived', 'complete']
    for r in events:
        assert r['ready'] == 200 and r['optional'] == 4096 * MIB and not r['body']
        assert r['events'] == events[0]['events'] and r['hard'] == 24576 * MIB
        assert r['headroom'] == r['limit'] - r['current']
        if r['label'] in ('limited', 'rejected', 'survived'):
            assert 0 < r['headroom'] < r['optional']
        else:
            assert r['limit'] == 20480 * MIB
        owner = r['objects']
        assert owner['state'] == 'ready' and owner['workers_started'] == 1
        assert owner['workers_reaped'] == owner['controller_failures'] == owner['controller_recoveries'] == 0
    rows = log['requests']
    assert [(r['name'], r['status']) for r in rows] == [
        ('create', 200), ('get', 200), ('page', 200), ('stream', 200),
        ('snapshot-denied', 503), ('page-denied', 503), ('stream-denied', 503),
        ('foreign', 404), ('small', 200), ('online', 200), ('retry', 200),
        ('retry-page', 200), ('resume', 200), ('followup', 200)]
    assert {r['name'] for r in rows if r['tenant'] == 'beta'} == {'foreign', 'online'}
    assert [r['name'] for r in rows if r['method'] == 'POST'] == ['create', 'online', 'followup']
    assert all(r['method'] in ('POST', 'GET') for r in rows)
    for indices in [(1, 4, 7, 10), (2, 5, 11), (3, 6)]:
        assert len({rows[i]['path'] for i in indices}) == 1
    for name in ('snapshot', 'page', 'stream'):
        denied = wire[name + '-denied.wire']
        assert set(json.loads(denied)) == {'error'} and json.loads(denied)['error']['code'] == CODE
    foreign = json.loads(wire['foreign.wire'])
    assert set(foreign) == {'error'} and foreign['error']['code'] == 'object_not_found'
    assert wire['get.wire'] == wire['retry.wire'] and wire['page.wire'] == wire['retry-page.wire']
    assert wire['stream.wire'] == wire['create.wire']
    assert wire['stream.wire'].endswith(wire['resume.wire'])
    assert wire['resume.wire'].startswith('event: response.completed\r\n')
    assert log['cursor'] == 8 and rows[12]['path'] == rows[3]['path'] + '&starting_after=8'
    frames = [json.loads(line[6:]) for line in wire['stream.wire'].splitlines() if line.startswith('data: ')]
    assert [f['sequence_number'] for f in frames] == list(range(10))
    snap = json.loads(wire['get.wire'])
    assert frames[-1]['response'] == snap and rows[1]['path'] == '/v1/responses/' + snap['id']
    assert rows[2]['path'] == rows[1]['path'] + '/input_items?limit=100&order=asc'
    assert rows[3]['path'] == rows[1]['path'] + '?stream=true&include_obfuscation=false'
    page, small = (json.loads(wire[k + '.wire']) for k in ['page', 'small'])
    assert not page['has_more'] and small['has_more'] and small['data'] == page['data'][:1]
    assert len(page['data']) == 2 and len(page['data'][1]['content']) == 176
    request = json.loads(wire['create.json'])
    assert request == json.loads(read('unit.json.gz')['fixture']) | dict(model=snap['model'], temperature=0,
                                                                         max_output_tokens=32)
    assert json.loads(wire['followup.json'])['previous_response_id'] == snap['id']
    assert log['answers'] == {'create': '42', 'online': '42', 'followup': '43'}
    end = [line for line in trace if ' event=end ' in line]
    assert len(end) == 3 and any('shutdown complete (0 in-flight remaining)' in line for line in trace)
    for line, (name, answer) in zip(end, log['answers'].items()):
        result = snap if name == 'create' else json.loads(wire[name + '.wire'])
        assert result['status'] == 'completed' and result['output'][0]['content'][0]['text'].strip() == answer
        assert 'id=' + result['id'] + ' ' in line and 'released=1 outcome=success' in line
    report, = [json.loads(line.split('] ', 1)[1]) for line in trace if 'server_destroyed' in line]
    assert not report['charged_bytes'] and not report['entries'] and not report['unknown_bytes']


def clients(wire, log):
    cases = runpy.run_path(str(HERE / 'replay.py'))['samples'](wire)
    assert not log['network'] and log['payload'] == sha(json.dumps(cases).encode())
    assert set(log['results']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                                    'node-6.34.0', 'node-7.47.0'}
    for sdk, outcome in log['results'].items():
        kind, version = sdk.split('-')
        assert outcome['version'] == version and outcome['cases'].keys() == cases.keys()
        for case, modes in outcome['cases'].items():
            assert set(modes) == ({'node'} if kind == 'node' else {'sync', 'asynchronous'})
            for row in modes.values():
                assert row['calls'] == ['POST', 'GET', 'GET', 'GET']
                assert row['position'] == 9 and row['id'] == cases[case]['id']
                assert row['text'].strip() == '42' and row['status'] == 'completed'
                assert len(row['failures']) == 2
                for i, failure in enumerate(row['failures']):
                    assert failure['id'] == row['id'] and failure['position'] == 1 and not failure['saw_output']
                    if i == 0 and case != 'rejected':
                        assert failure['exception'] == 'ResponseStreamProtocolError'
                    else:
                        assert failure['exception'] == 'InternalServerError' and failure['status'] == 503
                        assert failure['body'] == json.loads(cases[case]['steps'][i + 1][1]) and failure['code'] == CODE


def main():
    thor, data, http = read('thor.json'), read('observation.json.gz'), read('http.json.gz')
    live, sdk = data['result'], read('sdk.json.gz')
    builds(thor, live)
    lease(thor, data)
    business(live, http)
    clients(http['wire'], sdk)
    for idx in range(6):
        trial, capture, readers = deepcopy((live, http, sdk))
        if idx == 0:
            trial['business']['requests'][6]['status'] = 200
        if idx == 1:
            capture['wire']['foreign.wire'] = capture['wire']['get.wire']
        if idx == 2:
            capture['wire']['retry-page.wire'] += ' '
        if idx == 3:
            trial['business']['observations'][3]['objects']['workers_started'] += 1
        case = readers['results']['python-2.8.1']['cases']['rejected']['sync']
        if idx == 4:
            case['calls'].append('POST')
        if idx == 5:
            case['failures'][0]['position'] = 8
        try:
            business(trial, capture)
            clients(capture['wire'], readers)
        except AssertionError:
            continue
        raise AssertionError(idx)
    print('Verified Responses read admission, 14 TLS requests, 30 SDK recoveries and 6 rejected mutations.')


if __name__ == '__main__':
    main()
