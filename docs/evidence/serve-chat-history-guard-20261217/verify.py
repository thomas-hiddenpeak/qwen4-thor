"""Verify conditional reads and writes, SDK replay and cleanup without a model."""
import gzip
import re
import sys
from urllib.parse import parse_qsl, urlsplit
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-chat-delete-retry-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==794
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==38
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==2
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] | {'libq4t_server.a':old['server']} == new['retained']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    changed = {'src/server/'+s+'.cpp' for s in ('chat_http','chat_storage','object_worker','chat_capabilities')}
    changed.add('include/q4t/server/chat_storage.h')
    assert len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}==changed
    assert new['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(new['objects'])==19 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest()==after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    ingress = read('ingress.json.gz')
    assert live['ingress']==ingress['binary']!=ingress['prior']
    assert ingress == read('ingress.json.gz', PRIOR)
    assert len(ingress['objects'])==22
    files={k:v for r in ingress['objects'].values() for k,v in r['inputs'].items()}
    assert len(files)==91 and 'src/service/ingress_transport.cpp' in files
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in files.items())
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = read('unit.json.gz',PRIOR)['units-link']['linked']
    for mode,pins,log in [('baseline',old,'link-baseline'),('candidate',new,'link-candidate'),('units',new,'link-units')]:
        link=unit[mode+'-link']
        assert link['engine']==pins['engine'] and link['manifest']==pins['source_manifest']
        assert link['linked']==linked|{'libq4t_server.a':pins['server']}
        assert mode+' '+link['binary'] in logs[log+'.log']
        for name,pin in link['inputs'].items():
            assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==pin
    assert unit['baseline-link']['inputs']==unit['candidate-link']['inputs']
    assert len(set(unit['tests'])) == 23 and '23 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert sum(k.startswith('chat_history_condition_') for k in unit['tests']) == 3
    assert unit['before'] == [
        '0 0 200 answer-A 200 input-B 200 200 from-a 200 404',
        '1 0 400 answer-A 400 invalid_request 400 400 untouched 400 200']
    assert unit['after'] == [
        '0 1 200 answer-A 200 input-B 200 200 from-a 200 404',
        '1 1 200 answer-A 409 stored_chat_history_changed 409 409 untouched 409 200']
    assert not any('warning:' in log for log in logs.values())


def business(live):
    result = live['business']
    assert result['model_pid'] == live['pid'] and result['status'] == 'PASS'
    assert result['answers'] == {'create-a': '42', 'create-b': '43'}
    assert read('requests.json.gz') == result['requests']
    rows = {r['name']: r for r in result['requests']}
    assert len(result['requests']) == len(rows) == 21
    assert list(rows) == (
        'create-a detail-a first-a last-a edit-a lookup-a latest-a erase-a create-b '
        'stale-detail stale-messages stale-post stale-lookup stale-erase detail-b '
        'first-b last-b foreign latest-b erase-b gone').split()
    wire = read('wire.json.gz')
    assert len(wire) == 27 and not any(x in str(wire) for x in (
        'Bearer ', 'cancel_token', 'gateway_token'))
    bodies = {name: json.loads(wire[name+'.wire']) for name in rows}
    tags = {side: rows['detail-'+side]['history'][0] for side in ('a','b')}
    assert tags['a'] != tags['b'] and all(re.fullmatch('[0-9a-f]{32}', t) for t in tags.values())
    cid = 'chatcmpl-guard-thor'
    base = '/v1/chat/completions'
    for name, row in rows.items():
        action, _, side = name.partition('-')
        stale = action == 'stale'
        creation = action == 'create'
        tag = tags['a' if stale or side == 'a' else 'b']
        page = action in ('first', 'last') or name == 'stale-messages'
        if creation or action in ('edit','lookup') or name in ('stale-post','stale-lookup'):
            method = 'POST'
        elif action == 'erase' or name in ('stale-erase','foreign'):
            method = 'DELETE'
        else:
            method = 'GET'
        status = 409 if stale else 404 if name in ('foreign','gone') else 200
        target = urlsplit(row['path'])
        assert not (target.scheme or target.netloc or target.fragment)
        assert target.path == base + ('' if creation else '/'+cid) + ('/messages' if page else '')
        query = {} if creation or action == 'detail' else {'q4t_history_id':tag}
        if page:
            query['limit'] = '1'
            if not stale:
                query['order'] = 'asc'
            if action == 'last':
                query['after'] = bodies['first-'+side]['last_id']
        assert sorted(parse_qsl(target.query, keep_blank_values=True, strict_parsing=True)) == sorted(query.items())
        assert row['status'] == status and row['method'] == method
        assert row['tenant'] == ('beta' if name == 'foreign' else 'alpha')
        assert row['keyed'] == (name in ('edit-a','lookup-a','stale-lookup'))
        assert row['history'] == ([tag] if status == 200 and method == 'GET' else [])
        assert row['retry'] == (['false'] if stale else [])
        body = bodies[name]
        if status != 200:
            assert set(body) == {'error'} and body['error']['code'] == (
                'stored_chat_history_changed' if stale else 'object_not_found')
        elif method == 'DELETE':
            assert body == dict(id=cid, object='chat.completion.deleted', deleted=True)
        if method == 'POST' and not creation:
            payload = dict(metadata={'test':'edited'})
            if 'lookup' in name:
                payload['q4t_replay_only'] = True
            assert json.loads(wire[name+'.request']) == payload
    for side in tags:
        name = 'create-'+side
        req = json.loads(wire[name+'.request'])
        body = bodies[name]
        assert req['store'] is True and req['request_id'] == cid == body['id']
        assert req['metadata'] == body['metadata'] == {'test':side.upper()}
        assert req['temperature'] == 0 and body['choices'][0]['finish_reason'] == 'stop'
        assert result['answers'][name] == body['choices'][0]['message']['content']
        assert body == bodies['detail-'+side]
        modified = dict(body, metadata={'test':'edited'}) if side == 'a' else body
        assert bodies['latest-'+side] == modified
        assert len(req['messages']) == 2
        for key, msg in zip(('first-', 'last-'), req['messages'], strict=True):
            page = bodies[key+side]
            assert page['has_more'] == (key == 'first-')
            assert page['first_id'] == page['last_id'] == page['data'][0]['id']
            assert page['data'] == [dict(msg, name=None, content_parts=None, id=page['last_id'])]
    assert bodies['edit-a'] == bodies['lookup-a'] == bodies['latest-a']
    for key in ('first-', 'last-'):
        assert bodies[key+'a']['last_id'] == bodies[key+'b']['last_id']
        assert bodies[key+'a']['data'] != bodies[key+'b']['data']


def clients():
    meta = read('readback.json')
    prior = read('readback.json', HERE.parent/'serve-page-framing-20261217')
    assert prior['final_archive_sha256'] == meta['previous_archive_sha256'] != meta['final_archive_sha256']
    assert prior['files'].keys() == meta['files'].keys() and len(meta['files']) == 8
    assert set(meta['changed']) == {p for p,v in meta['files'].items() if prior['files'][p] != v} == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    for p, digest in meta['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == digest
    data = read('clients.json.gz')
    logs = data['logs']
    assert len(data['commands']) == len(logs) == 13
    total = 0
    for cmd in data['commands']:
        path = Path(cmd[-1])
        log = logs[f'check-{path.parent.name}-{path.name}.log']
        if path.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ',log,re.M)[1])
        elif path.suffix == '.mjs':
            assert all('# '+s+' 0' in log for s in ('skipped','fail','cancelled','todo'))
            total += int(re.search(r'^# pass (\d+)',log,re.M)[1])
        elif path.name == '--self-check':
            audit = json.loads(log)
            assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
        else:
            assert path.name == '--check' and not log
    assert total == 436
    sys.path.insert(0,str(HERE))
    from cases import cases
    plans = cases()
    assert len(plans) == 12 and sum(len(c['steps']) for c in plans.values()) == 19
    expected = {'python':{'stdlib'}, 'node-6.34.0':{'node'}, 'node-7.47.0':{'node'}}
    for version in ('2.8.1','2.33.0','3.42.1','3.55.1'):
        expected['python-'+version] = {'sync','async'}
    assert data['results'].keys() == expected.keys()
    for client, modes in data['results'].items():
        assert modes.keys() == expected[client]
        for results in modes.values():
            assert results.keys() == plans.keys()
            for name,case in plans.items():
                assert results[name] == dict(outcome=case['outcome'],
                    requests=[['GET', s['query']] for s in case['steps']]), (client,name)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Verification requires the normal Python interpreter')
    data = read('observation.json.gz')
    service(data)
    build(data['after'])
    business(data['after'])
    clients()
    print('23 native and 436 targeted tests, 132 replay cases, 21 TLS requests, 2 generations, rev794 unchanged')
