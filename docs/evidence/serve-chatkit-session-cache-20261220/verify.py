"""Verify the native build, isolated TLS results and ChatKit cache headers without a device."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chatkit-session-status-20261220'


def load(name, here=HERE):
    path = here / name
    return json.loads(gzip.decompress(path.read_bytes()) if name.endswith('.gz') else path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def builds(live):
    old, new = load('native.json.gz', PRIOR), load('native.json.gz')
    before, after = load('sources.json.gz', PRIOR), load('sources.json.gz')
    assert before.keys() == after.keys() and new['sources'] == len(after) == 1157
    assert new['source_manifest'] == sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()
    assert new['engine'] == live['engine'] != live['registered_engine']
    assert new['protocol'] == live['protocol'] != old['protocol']
    assert [new['prior'], new['prior_server'], new['prior_protocol']] == [
        old['engine'], old['server'], old['protocol']]
    assert new['retained'] == old['retained'] | {'libq4t_server.a':new['server']}
    changed = {'include/q4t/server/http_request.h', 'include/q4t/server/http_response.h',
               'src/server/chat_http.cpp', 'src/server/http_request.cpp', 'src/server/http_response.cpp'}
    assert {name for name in before if before[name] != after[name]} == changed
    assert new['changed'] == {name:[before[name], after[name]] for name in changed}
    assert len(new['objects']) == 200
    for name in changed:
        prior = load('review.json.gz')['original']['sources']
        assert prior.get(name, digest(ROOT/name)) == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    link = load('units-link.json')
    assert link['engine'] == live['engine'] and link['linked']['libq4t_server.a'] == new['server']
    assert link['manifest'] == new['source_manifest']
    for name, value in link['inputs'].items():
        current = digest((ROOT if '/' in name else HERE)/name)
        assert load('review.json.gz')['original']['sources'].get(name,current) == value
    required = (HERE/'required.txt').read_text().splitlines()
    assert {'http_chatkit_session_cache_policy_precedes_header_validation',
            'server_http_no_store_combines_request_and_response_policies'} <= set(required)
    assert len(set(required)) == len(required) == 7
    results = (HERE/'units.txt').read_text().splitlines()
    assert results[-1] == '7 tests, 7 passed, 0 failed, 0 skipped'
    assert sorted(results[:-1]) == sorted('[PASS] ' + v for v in required)
    ingress = load('ingress.json.gz')
    assert len(ingress['objects']) == 22 and live['ingress'] == ingress['binary']
    assert ingress['binary'] != ingress['prior']
    assert all(digest(ROOT/k) == v for obj in ingress['objects'].values() for k,v in obj['inputs'].items())
    assert ingress['binary'] != load('ingress.json.gz', PRIOR)['binary']
    assert any('include/q4t/server/http_request.h' in o['inputs'] for o in ingress['objects'].values())


def device(live):
    lease, monitor = load('lease.json'), load('monitor.json.gz')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend'] == 'nvml' and lease['poll_interval_seconds'] == 1
    worker = lease['nvml_session']
    assert worker['status'] == 'OK' and worker['worker_reaped'] and worker['worker_returncode'] == 0
    events, queries = monitor['events'], monitor['nvml-queries']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and 0 < events[-1]['monotonic']-events[0]['monotonic'] < 300
    assert all(not row['conflicts'] for row in events if row['event'] in ('preflight', 'monitor'))
    assert len(queries) == worker['completed_queries'] == worker['queries'] == 41
    assert all(row['status'] == 'OK' and row['worker_pid'] == worker['worker_pid'] for row in queries)
    assert {pid for row in queries for pid in row['pids']} == {live['pid']}
    pub = load('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert pub['publication_revision'] == live['registered_revision'] == 794 and pub['desired'] == 'STOPPED'
    assert live['registered_engine'] == pub['engine'] and pub['primary'] == live['manifest']
    assert pub['protected_files'] == live['protected'] == 13 and live['protected_unchanged']
    assert live['status'] == 'PASS' and live['model_exit'] == 0 and live['starts'] == 1
    assert live['ports_free'] and live['credentials_removed']
    quota = live['quota_exit']
    assert quota['event'] == 'server_destroyed' and quota['enabled']
    assert all(quota[key] == 0 for key in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes'))


def business(result):
    requests = result['requests']
    assert result['status'] == 'CAPTURED' and len(requests) == 16
    assert [(r['name'],r['code']) for r in requests] == [
        ('agent',201), ('issue',200), ('active',200), ('unrelated',200), ('before',200),
        ('cancel',200), ('after',200), ('tls-status',200), ('no-beta',400), ('query',400),
        ('other',404), ('method',405), ('retry',409), ('unauthorized',400),
        ('tls-other',404), ('archive',200)]
    index = {r['name']:r for r in requests}
    for row in requests:
        public = row['name'] in ('agent', 'tls-status', 'tls-other', 'archive')
        assert (row['transport'], row['channel']) == (('tls',1) if public else ('backend',2))
        assert row['cache'] == ([] if row['name'] == 'unrelated' else ['no-store'])
    assert index['unrelated']['target'] == '/v1/models'
    base = '/v1/chatkit/sessions'
    issued = index['issue']['grant']
    assert index['issue']['target'] == base and issued['issued'] and issued['status'] == 'active'
    assert issued['id'].startswith('cksess_') and issued['expires_at'] > 0
    path = base+'/'+issued['id']
    assert index['cancel']['target'] == path+'/cancel' and index['cancel']['method'] == 'POST'
    assert index['cancel']['grant'] == dict(issued, status='cancelled')
    for key in ('active','before','after','tls-status'):
        row = index[key]
        assert row['method'] == 'GET' and row['target'] == path+'/status'
        assert row['current'] == dict(id=issued['id'], object='q4t.chatkit.session_status',
                                      expires_at=issued['expires_at'],
                                      status='active' if key in ('active','before') else 'cancelled')
    for key in ('other','tls-other'):
        row = index[key]
        assert row['tenant'] == 'beta' and row['target'] == path+'/status'
        assert row['error'] == 'object_not_found' and 'current' not in row
    assert index['no-beta']['selector'] is None and index['no-beta']['error'] == 'beta_required'
    assert index['query']['error'] == 'invalid_request'
    assert index['method']['allow'] == 'POST' and index['method']['error'] == 'method_not_allowed'
    assert index['retry']['error'] == 'stored_write_outcome_unknown'
    assert index['retry']['retry'] == 1 and index['retry']['retry_hint'] == 'false'
    assert index['unauthorized']['error'] == 'invalid_client_header'
    assert all(s not in json.dumps(result) for s in ('cksec_', 'Bearer ', 'PRIVATE KEY'))


def review():
    data = load('review.json.gz')
    first = load('native.json.gz')
    fixed = load('fixed-native.json.gz')
    sources = load('fixed-sources.json.gz')
    original = load('sources.json.gz')
    assert data['head'] == 'be912545ba62fe1baf5360db1ade483a393a0f52'
    assert fixed['prior'] == first['engine'] != fixed['engine']
    assert fixed['prior_protocol'] == first['protocol'] != fixed['protocol']
    assert fixed['prior_server'] == first['server'] != fixed['server']
    assert sha256(gzip.decompress((HERE/'fixed-sources.json.gz').read_bytes())).hexdigest() == fixed['source_manifest']
    paths = {'src/server/chat_http.cpp', 'src/server/http_response.cpp'}
    assert sources.keys() == original.keys()
    assert paths == {k for k in sources if sources[k] != original[k]}
    assert fixed['changed'] == {k:[original[k], sources[k]] for k in paths}
    assert all('CMakeFiles/q4t_server.dir/'+k+'.o' in fixed['objects'] for k in paths)
    assert all(sources[k] == digest(ROOT/k) for k in paths)
    assert len(fixed['objects']) == 10
    assert fixed['retained'] == first['retained'] | {'libq4t_server.a':fixed['server']}
    for label, build in [('negative_link',first), ('updated_link',fixed)]:
        link = data[label]
        assert link['linked']['libq4t_server.a'] == build['server'] and link['engine'] == build['engine']
        assert link['manifest'] == build['source_manifest']
        for name, value in link['inputs'].items():
            assert digest((ROOT if '/' in name else HERE)/name) == value
    test = 'server_http_exception_cache_policy_is_request_scoped'
    assert '[FAIL] '+test in data['negative'] and 'Cache-Control: no-store' in data['negative'][0]
    assert '[PASS] '+test in data['fixed'] and data['fixed'][-1] == '5 tests, 5 passed, 0 failed, 0 skipped'
    assert data['configs'][-1] == 'OK'
    assert data['nginx'] == '38c84d74ea5e54b177afba3926a4a60d9597e648e01e5c11401791d6f8a64ace'
    expected = {(entry, tenant, upstream) for entry in ('nginx','native')
                for tenant in ('alpha','beta') for upstream in ('no-store',None,'no-cache')}
    for label in ('original','updated'):
        phase = data[label]
        assert phase['ingress'] == load('ingress.json.gz')['binary']
        for name, value in phase['sources'].items():
            if label == 'updated':
                assert value == digest(ROOT/name)
            assert data['original']['sources'][name] != data['updated']['sources'][name]
        lease = phase['lease']
        assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
        assert lease['compute_backend'] == 'nvml' and lease['nvml_session']['status'] == 'OK'
        assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries'] > 0
        rows = phase['observations']
        assert len(rows) == len(expected)
        assert {(r['entry'],r['client'],r['upstream']) for r in rows} == expected
        for row in rows:
            headers = ['no-store']
            if row['entry'] == 'nginx' and (row['upstream'] == 'no-cache' or
                                           label == 'original' and row['upstream'] == 'no-store'):
                headers.insert(0,row['upstream'])
            assert row['status'] == 200 and row['headers'] == headers


if __name__ == '__main__':
    review()
    live = load('thor.json')
    builds(live)
    device(live)
    business(live['business'])
    print('Five review checks and 24 before/after proxy requests passed.')
    print('Seven HTTP checks, one isolated model, 12 direct HTTP requests, four native TLS requests.')
