"""Verify the native build, isolated TLS results and SDK decisions without a device."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-media-fields-20261220'
sys.path.insert(0, str(HERE))
import readers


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
    changed = {'include/q4t/server/application_routes.h', 'src/server/chat_capabilities.cpp',
               'src/server/chatkit_threads.cpp', 'src/server/chatkit_sessions.cpp'}
    assert {name for name in before if before[name] != after[name]} == changed
    assert new['changed'] == {name:[before[name], after[name]] for name in changed}
    assert len(new['objects']) == 385
    for name in changed:
        assert digest(ROOT/name) == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    link = load('units-link.json')
    assert link['engine'] == live['engine'] and link['linked']['libq4t_server.a'] == new['server']
    assert link['manifest'] == new['source_manifest']
    for name, value in link['inputs'].items():
        assert digest((ROOT if '/' in name else HERE)/name) == value
    required = (HERE/'required.txt').read_text().splitlines()
    assert len(set(required)) == len(required) == 6
    results = (HERE/'units.txt').read_text().splitlines()
    assert results[-1] == '6 tests, 6 passed, 0 failed, 0 skipped'
    assert sorted(results[:-1]) == sorted('[PASS] ' + v for v in required)
    ingress = load('ingress.json.gz')
    assert len(ingress['objects']) == 22 and live['ingress'] == ingress['binary']
    assert ingress['binary'] != ingress['prior']
    assert all(digest(ROOT/k) == v for obj in ingress['objects'].values() for k,v in obj['inputs'].items())
    helpers = load('helpers.json')
    assert helpers['previous'] == load('helpers.json', HERE.parent/'serve-conversation-pages-20261220')['current']
    assert helpers['current'] == {k:digest(readers.SOURCE/k) for k in helpers['previous']}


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
    assert len(queries) == worker['completed_queries'] == worker['queries'] == 46
    assert all(row['status'] == 'OK' and row['worker_pid'] == worker['worker_pid'] for row in queries)
    assert {pid for row in queries for pid in row['pids']} == {live['pid']}
    pub = load('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert pub['publication_revision'] == live['registered_revision'] == 794 and pub['desired'] == 'STOPPED'
    assert live['registered_engine'] == pub['engine'] and pub['primary'] == live['manifest']
    installed = load('installed.json')
    for role in ('primary', 'fallback'):
        assert installed[role]['manifest'] == pub[role]
        assert installed[role]['operations'] == {
            '/v1/chatkit/sessions':['post'], '/v1/chatkit/sessions/{session_id}/cancel':['post']}
    assert pub['protected_files'] == live['protected'] == 13 and live['protected_unchanged']
    assert live['status'] == 'PASS' and live['model_exit'] == 0 and live['starts'] == 1
    assert live['ports_free'] and live['credentials_removed']
    quota = live['quota_exit']
    assert quota['event'] == 'server_destroyed' and quota['enabled']
    assert all(quota[key] == 0 for key in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes'))


def business(result):
    base = '/v1/chatkit/sessions'
    assert result['status'] == 'PASS' and result['sdk'] == 'python-3.55.1'
    assert result['contract'] == dict(method='GET', path=base+'/{session_id}/status',
                                      retention_after_expiry_seconds=86400, client_secret=False)
    assert result['cancel_result'] == 'APIConnectionError'
    rows = result['requests']
    items = {r['name']:r for r in rows}
    assert len(rows) == len(items) == 16
    assert [(r['name'], r['status']) for r in rows] == [
        ('capabilities',200), ('agent',201), ('create',200), ('active',200),
        ('missing-beta',400), ('other-tenant',404), ('invalid-key',401), ('query',400),
        ('retry-read',200), ('discard-cancel',200), ('sdk-status',200), ('other-after',404),
        ('short',200), ('natural-expiry',200), ('unchanged',200), ('archive',200)]
    assert items['missing-beta']['beta'] is None and items['missing-beta']['error'] == 'beta_required'
    assert items['invalid-key']['tenant'] == 'invalid' and items['retry-read']['retry'] == '1'
    assert all(items[k]['tenant'] == 'beta' and items[k]['error'] == 'object_not_found'
               for k in ('other-tenant','other-after'))
    assert all(item['beta'] == 'chatkit_beta=v1' for item in rows
               if item['path'].startswith(base) and item['name'] != 'missing-beta')
    first = items['active']['projection']
    path = base+'/'+first['id']
    assert [(r['method'],r['path']) for r in rows if r['path'].endswith('/cancel')] == [('POST',path+'/cancel')]
    assert items['discard-cancel']['retry'] == items['sdk-status']['retry'] == '0'
    for key, status in [('active','active'), ('retry-read','active'), ('sdk-status','cancelled'),
                        ('unchanged','cancelled'), ('natural-expiry','expired')]:
        item = items[key]
        obj = item['projection']
        assert set(obj) == {'id','object','status','expires_at'}
        assert obj['status'] == status and obj['object'] == 'q4t.chatkit.session_status'
        assert item['method'] == 'GET' and item['path'] == base+'/'+obj['id']+'/status'
        if status != 'expired':
            assert obj == dict(first, status=status)
        else:
            assert obj['id'] != first['id'] and obj['expires_at'] < first['expires_at']
    for key in ('missing-beta','invalid-key','other-tenant','other-after'):
        assert items[key]['path'] == path+'/status'
    assert all(s not in json.dumps(result) for s in ('cksec_', 'Bearer ', 'PRIVATE KEY'))


if __name__ == '__main__':
    live = load('thor.json')
    builds(live)
    device(live)
    business(live['business'])
    readers.check(load('observed.json.gz'))
    print('ChatKit status passed on Thor. Six native tests, one TLS service, 16 requests and one cancellation.')
