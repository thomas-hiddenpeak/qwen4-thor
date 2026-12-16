"""Verify durable receipt expiration and explicit SDK lookup after process exit."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-conversation-write-memory-20261216'
INGRESS = HERE.parent / 'serve-stored-write-keys-20261216'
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
    assert set(before) == set(current) and len(current) == 1155
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}
    assert delta == {'include/q4t/server/stored_write.h', 'src/server/stored_write.cpp',
                     'src/server/chat_capabilities.cpp', 'src/server/object_retention.cpp',
                     'src/server/chat_storage.cpp'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 179 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 131
    for k, h in new['reused'].items():
        assert h == prior['objects'][k] == new['objects'][k]
    assert new['retained'] == prior['retained']
    assert new['protocol'] != prior['protocol'] and new['engine'] != prior['engine']
    ingress = read('ingress.json.gz', INGRESS)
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
    assert build['inputs'] == 1155 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/('tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    old = unit['before']
    assert old['source_manifest'] == prior['source_manifest']
    old_sources = read('unit.json.gz', PRIOR)['build']['test_sources']
    initial = (ROOT/'tests/server_chat_storage_test.cpp').read_text()
    initial = initial.replace('#include "q4t/server/stored_write.h"\n', '')
    initial = (initial[:initial.index('Q4T_TEST(stored_receipt_expiry_')] +
               initial[initial.index('Q4T_TEST(stored_replay_only_'):])
    assert old['test_sources'] == {
        **old_sources, 'server_chat_storage_test.cpp':sha256(initial.encode()).hexdigest()}
    assert old['linked'] == {**build['linked'], 'libq4t_server.a': prior['server']}
    checks = unit['logs']
    assert all('warning:' not in checks[k] for k in ['native.log','old/build.log','unit-01/build.log'])
    assert 'stored_write.cpp 0' in checks['old/host-list.log']
    for name in ('object_retention', 'chat_storage', 'conversation_state', 'stored_write'):
        assert name+'.cpp 1' in checks['host-list.log']
        assert (ROOT/'cmake/HostTestSources.cmake').read_text().count('/src/server/'+name+'.cpp\n')==1
    assert {'stored_write.cpp','object_retention.cpp'} <= build['test_sources'].keys()
    targets = set(unit['targets'])
    assert len(targets)==len(unit['targets'])==61
    assert set(read('unit.json.gz',PRIOR)['targets']) <= targets
    required = {'stored_receipt_retention_releases_unrelated_expired_quota',
                'stored_receipt_expiry_does_not_wait_for_physical_collection',
                'stored_replay_only_never_issues_an_unconfirmed_mutation',
                'stored_keyed_writes_reopen_without_replacing_later_changes',
                'stored_write_key_and_resource_share_quota_and_single_winner',
                'conversation_mutations_reserve_history_before_write_or_compaction',
                'conversation_keyed_compaction_replays_without_another_model_plan',
                'conversation_compact_commit_rechecks_pressure_after_generation',
                'object_retention_stored_write_receipts_are_expiring_lookups',
                'chat_capabilities_native_responses_state_and_recovery'}
    assert required <= targets
    assert required <= set((ROOT/'tools/release/required_host_tests.txt').read_text().splitlines())
    before, after = checks['old/unit.log'], checks['unit-01/unit.log']
    assert '2 tests, 0 passed, 2 failed, 0 skipped' in before
    assert 'uncertain=3 eligible=0 quota=429 recovered=1' in before
    assert 'uncertain=0 eligible=1 quota=200 recovered=1' in after
    assert before.count('miss=400 stripped=400 invalid=400 hit=400')==4
    assert after.count('miss=409 stripped=400 invalid=400 hit=200')==4
    assert all('[PASS] ' + n + '\n' in after for n in targets)
    assert '61 tests, 61 passed, 0 failed, 0 skipped' in after
    assert len(checks['checks.log'].splitlines())==6
    assert all(line.endswith(' 0') for line in checks['checks.log'].splitlines())
    for i,n in enumerate((10,19,13)):
        log=checks[f'checks-{i}.log']
        assert f'Ran {n} tests' in log and log.endswith('\nOK\n')
    inv = json.loads(checks['checks-3.log'])
    assert inv['inventory_current'] and inv['mutation_checks']==41 and not inv['errors']
    assert not checks['checks-4.log'] and json.loads(checks['checks-5.log'])['definitions']==4871
    assert all(name in checks['preflight.log'] for name in CASES)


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
            assert not s['body'] and s['optional']==samples[0]['optional']
            assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def business(b):
    assert b['answers'] == dict(chat='1 2 3 4 5 6', online='43')
    wire = b['wire']
    rows = {r['name']: r for r in b['requests']}
    assert set(wire)==set(rows) and len(rows)==len(b['requests'])==53
    assert len({r['headers']['x-request-id'] for r in rows.values()})==53
    errors = dict(changed='idempotency_key_conflict', route='idempotency_key_conflict',
                  unknown=REPLAY, unplanned=REPLAY, gone='stored_result_unavailable')
    errors['other-owner'] = REPLAY
    result = {name: json.loads(value) for name, value in wire.items()}
    for name, row in rows.items():
        if name in ('stripped','invalid'):
            assert row['status']==400 and result[name]['error']['code']=='invalid_request'
            continue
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
        first, restarted = client['first'], client['restarted']
        assert len(first['calls'])==len(restarted['calls'])==len(ops)
        assert first['outcomes']==[dict(lost=True)]*len(ops)
        assert len(restarted['outcomes'])==len(ops)
        for index, op in enumerate(ops):
            name = sdk + '-' + op
            a,z = first['calls'][index], restarted['calls'][index]
            assert a['result']==dict(lost=True)
            assert json.loads(z['body'])==dict(json.loads(a['body']), q4t_replay_only=True)
            payload = (dict(items=[dict(role='user',content=sdk+' one record')])
                       if op=='append' else dict(metadata=dict(writer=sdk)))
            assert json.loads(a['body'])==payload
            for i, call in enumerate((a,z)):
                row=rows[name+('-lookup' if i else '-0')]
                assert row['method']==call['method']=='POST' and row['tenant']=='alpha'
                assert row['path']==call['path']==routes[op]
                assert row['stored']==call['key']=='write-'+name
                assert row['retry']==call['retry']=='0' and call['case']==index
                assert row['body']==call['body']
            original = result[name+'-0']
            assert original == result[name+'-lookup']
            assert z['result']==dict(status=200,body=wire[name+'-lookup'],headers=rows[name+'-lookup']['headers'])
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
            assert restarted['outcomes'][index]==dict(status=200,id=item['id'])
    assert result['items']==result['items-final'] and not result['items']['has_more']
    assert result['items']['data'][1:]==appended and len({i['id'] for i in appended})==3
    assert len(set(created + [result['independent']['id'], result['conversation']['id']]))==4
    assert result['independent']==result['independent-lookup']
    first = rows['python-2.8.1-create-0']
    lookup = dict(json.loads(first['body']),q4t_replay_only=True)
    assert json.loads(rows['independent']['body'])==json.loads(first['body'])
    for key in ('other-owner','independent-lookup','stripped','route','gone','unknown'):
        assert json.loads(rows[key]['body'])==lookup
    for name in ('changed','route','gone','other-owner','independent','independent-lookup'):
        assert rows[name]['stored']==first['stored']
    assert {k for k,r in rows.items() if r['tenant']=='beta'}=={
        'other-owner','online','independent','independent-lookup'}
    assert rows['route']['path']==conv and rows['changed']['path']==base
    assert json.loads(rows['changed']['body'])['metadata']!=lookup['metadata']
    assert rows['unknown']['stored']=='fresh' and rows['stripped']['stored'] is None
    assert json.loads(rows['invalid']['body'])['q4t_replay_only'] is False
    assert json.loads(rows['unplanned']['body'])==dict(
        items=[dict(type='compaction_trigger')], q4t_replay_only=True)
    assert result['removed']['deleted'] and result['removed']['id']==created[0]
    assert rows['removed']['method']=='DELETE'
    assert result['capabilities']['application_state']['stored_write_receipts']==dict(
        header='Idempotency-Key',lookup_field='q4t_replay_only',lookup_value=True,
        match='same_client_key_target_and_body',retention_seconds=86400,
        post_paths=[base,base+'/{conversation_id}',base+'/{conversation_id}/items',
                    '/v1/chat/completions/{completion_id}'],missing_receipt=REPLAY)


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    live=data['after']['business']
    business(live)
    changes=['capabilities','items-final','other-owner','changed','gone','online',
             'independent-lookup','removed','unplanned','stripped','unknown','route']
    changes.extend(k for k in live['wire'] if k.endswith(('-lookup','-read')) and k not in changes)
    assert len(changes)==29
    for name in changes:
        bad=deepcopy(live)
        bad['wire'][name]=live['wire']['conversation']
        try:
            business(bad)
        except (AssertionError,KeyError):
            continue
        raise AssertionError('Accepted corrupted response '+name)
    print('PASS 61 native and 42 contract tests, 53 TLS requests, 11 restarted SDK lookups, '
          '2 generations, 29 negative checks.')


if __name__=='__main__':
    main()
