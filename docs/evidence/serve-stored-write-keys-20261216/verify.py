"""Offline verification of the SDK retries, TLS responses and persisted state."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-write-replay-20261216'
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
REPLAY = 'stored_write_outcome_unknown'
CASES = {
    'python-2.8.1': ('chat', 'create'),
    'python-2.33.0': ('conversation', 'append'),
    'python-3.42.1': ('chat', 'append'),
    'python-3.55.1': ('conversation',),
    'node-6.34.0': ('chat', 'append'),
    'node-7.47.0': ('conversation', 'create'),
}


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
    assert set(before) < set(current) and len(current) == 1155
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}
    assert delta == {
        'include/q4t/server/' + k + '.h' for k in (
            'http_request', 'http_framing', 'chat_storage', 'conversation_state', 'conversation_api')
    } | {'src/server/' + k + '.cpp' for k in (
        'chat_http', 'http_request', 'chat_storage', 'conversation_state', 'conversation_api')
    } | {'src/server/stored_write.cpp', 'include/q4t/server/stored_write.h'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 178 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 26
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz')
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
    assert run['ingress'] != read('ingress.json.gz', PRIOR)['binary']
    linked = read('primary-linked.json', ISSUED)['libraries']
    build = unit['build']
    assert build['inputs'] == 1155 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/('tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    checks = unit['logs']
    assert all('warning:' not in checks[k] for k in ['native.log','ingress.log','unit-01/build.log'])
    assert len(set(unit['targets'])) == 67
    assert {'http_stored_write_retry_count_is_unambiguous_and_request_local',
            'stored_sdk_replay_cannot_replace_a_later_write_or_append_twice',
            'stored_keyed_writes_reopen_without_replacing_later_changes',
            'stored_write_key_and_resource_share_quota_and_single_winner',
            'conversation_keyed_compaction_replays_without_another_model_plan',
            'http_stored_write_key_is_bounded_and_scoped_to_four_posts',
            'conversation_keyed_create_recovers_after_journal_commit_interruption'} <= set(unit['targets'])
    assert all('[PASS] ' + n + '\n' in checks['unit-01/unit.log'] for n in unit['targets'])
    assert '67 tests, 67 passed, 0 failed, 0 skipped' in checks['unit-01/unit.log']
    inv = json.loads(checks['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41
    assert not inv['errors'] and not checks['contract.log']


    for suite, count in [('contract', 9), ('gateway', 12), ('history_association', 19),
                         ('stored_history', 13)]:
        log = checks['test_' + suite + '.log']
        assert 'Ran ' + str(count) + ' tests' in log and log.endswith('\nOK\n')


def resources(data):
    lease = read('lease.json')
    thor = read('thor.json')
    assert thor['arch']=='aarch64' and 'Thor' in thor['model']
    assert thor['revision']==792 and thor['registered_state']=='STOPPED'
    assert thor['active_processes_remaining']==0 and thor['lease_released']
    assert thor['credentials_removed'] and thor['policy_removed']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['compute_backend']=='nvml' and lease['lease_inherited_by_child']
    nvml = lease['nvml_session']
    assert nvml['status']=='OK' and nvml['worker_reaped']
    assert nvml['queries']==nvml['completed_queries']==len(data['queries'])>0
    assert {q['status'] for q in data['queries']}=={'OK'}
    assert {tuple(q['pids']) for q in data['queries']}=={(),(data['after']['pid'],)}
    events=data['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<335
    for side in ('after',):
        cleanup=thor['cleanup'][side]
        assert cleanup['child']==0 and cleanup['removed']
        run=data[side]
        assert run['status']=='PASS' and run['starts']==1 and run['model_exit']==0 and run['ports_free']
        assert run['protected_unchanged'] and len(run['protected'])==13
        assert sum(' event=end ' in s and ' outcome=success ' in s for s in run['trace'])==2
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert [x['label'] for x in samples]==['baseline','loaded','complete']
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def gateways():
    probes = read('proxy.json.gz')
    old = read('agent-headers.json.gz', PRIOR)['baseline']
    for phase, report in probes.items():
        lease = report['lease']
        first = phase == 'proxy'
        # The first capture hooked application(), which skips generation.
        assert lease['status'] == ('COMMAND_FAILED' if first else 'COMPLETED')
        assert lease['child_returncode'] == int(first)
        assert lease['nvml_session']['worker_reaped']
        assert lease['nvml_session']['status'] == 'OK'
        assert report['events'][-1]['event'] == 'lease_released'
        assert report['queries'] and all(q['status'] == 'OK' and not q['pids']
                                         for q in report['queries'])
        assert not any(e.get('conflicts') or e.get('unreadable_processes')
                       for e in report['events'])
        assert ('FAILED (failures=2)' if first else '\nOK\n') in report['log']
        assert report['row']['native']['sha256'] == read('ingress.json.gz')['binary']
        assert report['row']['native']['cases'] == report['row']['nginx']['cases']
    first, fixed = [probes[k]['row'] for k in ('proxy', 'generation')]
    chat = '/v1/chat/completions'
    root = '/v1/conversations'
    conv = root + '/conv_repeat'
    posts = {chat + '/chatcmpl-test', root, conv, conv + '/items',
             conv + '/items?include%5B%5D=message.input_image.image_url',
             '/v1/agents/environments', '/v1/agents/sessions/agent_session_one/events'}
    for which in ('native', 'nginx'):
        for row in old[which]['cases'][6:8]:
            assert row['method']=='POST' and row['path'] in posts
            assert row['headers'][0][0]=='Idempotency-Key' and not row['received'][0][2]
        assert first[which]['sha256'] == fixed[which]['sha256']
        rows = first[which]['cases']
        assert len(rows)==21 and len(fixed[which]['cases'])==1
        seen=set()
        for row in rows:
            path, method = row['path'], row['method']
            if path == chat:
                assert row['status']==200 and row['received']==[]
                corrected, = fixed[which]['cases']
                assert dict(corrected, received=[]) == row
                row = corrected
            key = dict(row['headers']).get('Idempotency-Key')
            value = [key] if key and method=='POST' and path in posts else []
            assert row['status']==200 and row['received']==[[method, path, value]]
            seen.add((method, path, bool(key)))
        assert len(seen)==21
        assert {('POST', p, key) for p in posts for key in (True, False)} <= seen
        assert ('POST', chat, True) in seen


def business(b):
    assert b['answers'] == dict(chat='1 2 3 4 5 6', online='43')
    wire = b['wire']
    rows = {r['name']: r for r in b['requests']}
    assert set(wire)==set(rows) and len(rows)==len(b['requests'])==49
    assert len({r['headers']['x-request-id'] for r in rows.values()})==49
    errors = dict(changed='idempotency_key_conflict', route='idempotency_key_conflict',
                  unknown=REPLAY, unkeyed=REPLAY, gone='stored_result_unavailable')
    result = {name: json.loads(value) for name, value in wire.items()}
    for name, row in rows.items():
        assert row['status'] == (409 if name in errors else 200)
        if name in errors:
            assert row['headers']['x-should-retry'] == 'false'
            assert result[name]['error']['code'] == errors[name]
    for name, answer in b['answers'].items():
        choice, = result[name]['choices']
        assert choice['message']['content'].strip()==answer and choice['finish_reason']=='stop'
    assert rows['online']['tenant']=='beta'
    chat = '/v1/chat/completions/' + result['chat']['id']
    base = '/v1/conversations'
    conv = base + '/' + result['conversation']['id']
    routes = dict(chat=chat, conversation=conv, create=base, append=conv+'/items')
    assert set(b['sdk']) == set(CASES)
    appended, created = [], []
    for sdk, ops in CASES.items():
        client = b['sdk'][sdk]
        assert len(client['calls'])==2*len(ops) and len(client['outcomes'])==len(ops)
        for index, op in enumerate(ops):
            name = sdk + '-' + op
            a, z = client['calls'][2*index:2*index+2]
            assert a['result']==dict(lost=True)
            assert a['body']==z['body']
            payload = (dict(items=[dict(role='user',content=sdk+' one record')])
                       if op=='append' else dict(metadata=dict(writer=sdk)))
            assert json.loads(a['body'])==payload
            for i, call in enumerate((a,z)):
                row=rows[name+'-'+str(i)]
                assert row['method']==call['method']=='POST' and row['tenant']=='alpha'
                assert row['path']==call['path']==routes[op]
                assert row['stored']==call['key']=='write-'+name
                assert row['retry']==call['retry']==str(i) and call['case']==index
                assert row['body']==call['body']
            original = result[name+'-0']
            assert original == result[name+'-1']
            assert z['result']==dict(status=200,body=wire[name+'-1'],headers=rows[name+'-1']['headers'])
            if op=='append':
                item, = original['data']
                assert item['content']==[dict(type='input_text',text=sdk+' one record')]
                appended.append(item)
            else:
                item=original
                assert item['metadata']==payload['metadata']
                if op=='create':
                    assert result[name+'-saved']==item
                    created.append(item['id'])
                else:
                    assert item['id']==result[op]['id']
                    assert result[name+'-competing']==result[name+'-read']==dict(
                        item, metadata=dict(writer='later-'+sdk))
            assert client['outcomes'][index]==dict(status=200,id=item['id'])
    assert result['items']==result['items-final'] and not result['items']['has_more']
    assert result['items']['data'][1:]==appended and len({i['id'] for i in appended})==3
    assert len(set(created + [result['independent']['id'], result['conversation']['id']]))==4
    assert result['independent']==result['independent-retry']
    first = rows['python-2.8.1-create-0']
    for key in ('independent','independent-retry'):
        assert rows[key]['tenant']=='beta'
        assert json.loads(rows[key]['body'])==json.loads(first['body'])
    for name in ('changed','route','gone','independent','independent-retry'):
        assert rows[name]['stored']==first['stored']
    assert rows['route']['path']==conv and rows['changed']['path']==base
    assert json.loads(rows['changed']['body'])!=json.loads(first['body'])
    assert rows['unknown']['stored']=='fresh' and rows['unkeyed']['stored'] is None
    assert rows['unknown']['retry']==rows['unkeyed']['retry']=='1'
    assert result['removed']['deleted'] and result['removed']['id']==created[0]
    assert rows['removed']['method']=='DELETE'


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    gateways()
    live=data['after']['business']
    business(live)
    bad_names = [label+'-'+op+'-1' for label,ops in CASES.items() for op in ops]
    bad_names += [label+'-'+ops[0]+'-read' for label,ops in CASES.items()]
    bad_names += ['items-final','independent-retry','changed','gone','unkeyed']
    for name in bad_names:
        bad=deepcopy(live)
        bad['wire'][name]=live['wire']['online']
        try:
            business(bad)
        except (AssertionError, KeyError):
            continue
        raise ValueError('Unexpected replacement accepted: '+name)
    print('PASS 67 native + 53 Python tests, 42 gateway cases, 49 TLS requests, '
          '11 recovered writes, 6 later writers,', len(bad_names), 'negative checks.')


if __name__=='__main__':
    main()
