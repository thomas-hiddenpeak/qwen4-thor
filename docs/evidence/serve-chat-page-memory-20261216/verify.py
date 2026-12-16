"""Check the archived projection, pressure, continuation and cleanup offline."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
PREVIOUS = HERE.parent / 'serve-response-reconcile-memory-20261216'
STAMPS = HERE.parent / 'serve-eval-sampling-memory-20261216'
CLIENT = HERE.parent / 'serve-stored-chat-replay-20261216'
CODE = 'chat_page_memory_exhausted'
MIB = 1 << 20


def read(file, directory=HERE):
    data = (directory / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith('.gz') else data)


def sha(data):
    return sha256(data).hexdigest()


def builds(thor, live):
    publication = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    registered = read('sources.json.gz', STAMPS)
    assert publication['publication_revision'] == thor['revision'] == live['registered_revision'] == 790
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
    previous = read('native.json', PREVIOUS)
    native = read('native.json')
    changed = {'src/server/chat_http.cpp', 'src/server/chat_storage.cpp',
               'include/q4t/server/chat_storage.h'}
    assert set(native['changed']) == changed | previous['changed'].keys()
    base = json.loads(registered['primary'])
    for k, (old, new) in native['changed'].items():
        assert old == base[k] and sha((ROOT / k).read_bytes()) == new != old
    assert all(native['changed'][k] == value for k, value in previous['changed'].items())
    assert native['sources'] == len(base) == 1152
    assert native['source_manifest'] == sha(gzip.decompress((HERE / 'sources.json.gz').read_bytes()))
    assert read('sources.json.gz') == base | {k: v[1] for k, v in native['changed'].items()}
    assert native['prior'] == live['registered_engine'] != live['engine'] == native['engine'] != previous['engine']
    assert native['protocol'] == live['protocol'] != previous['protocol']
    assert native['prior_protocol'] == packages['primary']['protocol']
    unit = read('unit.json.gz')
    deps = unit['deps']
    assert deps['checked'] == 631 and set(deps['source']) == native['objects'].keys()
    assert set(deps['source']) - set(deps['depfiles']) == {
        'CMakeFiles/q4t_server.dir/src/server/' + name + '.cpp.o'
        for name in ('chat_contract', 'chat_storage_options')}
    assert len(native['objects']) == 107 and len(native['reused']) == 91
    for name, digest in native['reused'].items():
        assert native['objects'][name] == digest == previous['objects'][name]
    for k in changed:
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + k + '.o' in native['objects'].keys() - native['reused'].keys()
    for tag, stamp in [('before', previous), ('after', native)]:
        build = unit['builds'][tag]
        assert build['linked']['libq4t_server.a'] == stamp['server']
        assert build['test_sources']['probe.cpp'] == sha((HERE / 'probe.cpp').read_bytes())
        assert build['test_sources']['entry.cpp'] == sha(unit['code']['entry.cpp'].encode())
        assert build['changed'] == {k: pair[1] for k, pair in stamp['changed'].items()}
    logs = unit['logs']
    assert 'stored=39880 public=78552 status=200 code= observations=0' in logs['before.log']
    assert '[FAIL] projected_read_pressure' in logs['before.log']
    assert 'stored=39880 public=78552 status=503 code=' + CODE + ' observations=1' in logs['after.log']
    assert '[PASS] projected_read_pressure' in logs['after.log']
    assert '25 tests, 25 passed, 0 failed, 0 skipped' in logs['unit.log']
    for test in logs['list'].splitlines():
        assert '[PASS] ' + test in logs['unit.log'] + logs['after.log']
    assert json.loads(logs['inventory.log'])['errors'] == []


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
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 38
    assert {q['status'] for q in queries} == {'OK'}
    assert {tuple(q['pids']) for q in queries} == {(), (live['pid'],)}
    assert plan['engine'] == live['engine'] and plan['model_starts'] == live['starts'] == 1
    assert plan['requests'] == 10 and plan['generations'] == 3
    assert plan['drivers'] == {k: sha((HERE / k).read_bytes()) for k in ['business.py', 'device.py']}
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    assert thor['lease_released'] and thor['domain']['removed'] and not thor['domain']['child']
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live, snapshot):
    log, trace, wire = live['business'], snapshot['trace'], snapshot['wire']
    assert log['status'] == 'PASS' and log['model_pid'] == live['pid']
    assert log['no_kernel_pressure'] and log['rejection'] == CODE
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
        ('create', 200), ('baseline', 200), ('denied', 503), ('foreign', 404), ('small', 200),
        ('completion', 200), ('online', 200), ('retry', 200), ('next', 200), ('followup', 200)]
    assert {r['name'] for r in rows if r['tenant'] == 'beta'} == {'foreign', 'online'}
    assert len({rows[k]['path'] for k in (1, 2, 3, 7)}) == 1
    assert [r['name'] for r in rows if r['method'] == 'POST'] == ['create', 'online', 'followup']
    parsed = {k: json.loads(v) for k, v in wire.items()}
    assert parsed['denied.wire']['error']['code'] == CODE
    assert all('data' not in parsed[k + '.wire'] for k in ('denied', 'foreign'))
    assert wire['retry.wire'] == wire['baseline.wire'] and len(wire['retry.wire'].encode()) == 78731
    assert parsed['completion.wire']['choices'] == parsed['create.wire']['choices']
    source = parsed['create.json']['messages']
    part = source[1]['content'][0]
    small, rest = (parsed[k + '.wire'] for k in ('small', 'next'))
    assert small['has_more'] and not rest['has_more'] and rows[8]['path'].endswith('&after=' + small['last_id'])
    assert small['data'] + rest['data'] == parsed['baseline.wire']['data']
    assert small['data'][0]['content'] == source[0]['content']
    assert rest['data'][0]['original_content_parts'] == [part]
    assert rest['data'][0]['refusal'] == part['refusal']
    assert parsed['followup.json']['messages'][:3] == source
    assert parsed['followup.json']['messages'][3]['content'] == parsed['create.wire']['choices'][0]['message']['content']
    assert log['answers'] == {'create': '42', 'online': '42', 'followup': '43'}
    assert len(trace) == 4 and 'shutdown complete (0 in-flight remaining)' in trace[3]
    for line, (name, answer) in zip(trace, log['answers'].items()):
        reply = parsed[name + '.wire']
        assert 'id=' + reply['id'] + ' ' in line and 'released=1 outcome=success' in line
        assert reply['choices'][0]['message']['content'].strip() == answer
    readers = read('readers.json')
    assert {r['reader'] for r in readers} == {'python', 'node-6.34.0', 'node-7.47.0'}
    for r in readers:
        assert r['requests'] == ['denied', 'small', 'denied', 'small', 'next']
        assert r['errors'] == [503, 503] and r['restored']
    for k, h in read('readback.json', CLIENT)['files'].items():
        assert sha((ROOT / k).read_bytes()) == h


def negative_controls(live, http):
    for name in ('allowed', 'leaked', 'changed', 'restarted'):
        result, snapshot = deepcopy(live), deepcopy(http)
        run = result['business']
        if name == 'allowed':
            run['requests'][2]['status'] = 200
        elif name == 'leaked':
            snapshot['wire']['foreign.wire'] = snapshot['wire']['baseline.wire']
        elif name == 'changed':
            snapshot['wire']['retry.wire'] += ' '
        else:
            run['observations'][4]['objects']['workers_started'] += 1
        try:
            business(result, snapshot)
        except AssertionError:
            continue
        raise AssertionError('Missed negative control ' + name)


if __name__ == '__main__':
    data, thor = read('observation.json.gz'), read('thor.json')
    builds(thor, data['result'])
    lease(thor, data)
    business(data['result'], read('http.json.gz'))
    negative_controls(data['result'], read('http.json.gz'))
    print('L2 stored Chat pages: 26 CPU cases, 1 launch, 10 TLS requests, 3 answers, 3 offline readers.')
