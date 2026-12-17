"""Check Batch publication, lookup through native prefixes and device cleanup."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-eval-write-recovery-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


BASE = HERE/'base-run'


def service(data, folder):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-storage-guard-release-20261216')['publication']
    record, lease = read('thor.json', folder), read('lease.json', folder)
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==792
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==(40 if folder == HERE else 41)
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released'] and record['cleanup']['after']['removed']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==(3 if folder == HERE else 2)
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    for r in live['business']['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def build(folder, live):
    final = folder == HERE
    new, old = read('native.json', folder), read('native.json', PRIOR)
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] == new['retained']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz', folder)
    assert len(after) == 1156 and before.keys() == after.keys()
    assert sha256(gzip.decompress((folder/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    changes = {'src/server/'+k+'.cpp' for k in ('batch_api', 'batch_jobs', 'batch_state',
               'stored_write', 'http_request', 'chat_capabilities', 'chat_http', 'eval_runs')}
    changes.update('include/q4t/server/'+k+'.h' for k in ('batch_api', 'batch_jobs', 'batch_state', 'stored_write'))
    if final:
        changes.add('include/q4t/server/http_request.h')
    assert {k for k in before if before[k] != after[k]} == changes
    assert new['changed'] == {name: [before[name], after[name]] for name in changes}
    assert len(new['objects']) == (142 if final else 111)
    ingress = read('ingress.json.gz', folder)
    previous = read('ingress.json.gz', PRIOR)
    assert live['ingress'] == ingress['binary'] != previous['binary']
    inputs = {k: v for obj in ingress['objects'].values() for k, v in obj['inputs'].items()}
    assert len(ingress['objects']) == 22 and len(inputs) == 91
    touched = {'src/service/ingress_main.cpp', 'src/server/http_request.cpp'}
    if final:
        touched.update('src/service/ingress_'+k+'.cpp' for k in ('websocket','transport','proxy'))
    assert {k for k, obj in ingress['objects'].items() if obj != previous['objects'][k]} == {
        'CMakeFiles/q4t_ingress.dir/'+k+'.o' for k in touched}
    for name in changes:
        if final or name != 'src/server/http_request.cpp':
            assert sha256((ROOT/name).read_bytes()).hexdigest() == after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    assert inputs['src/server/http_request.cpp'] == after['src/server/http_request.cpp']
    if final:
        base = read('sources.json.gz', BASE)
        assert {k for k in base if after[k] != base[k]} == {
            'include/q4t/server/http_request.h', 'src/server/http_request.cpp'}
        for name in touched | {'include/q4t/server/http_request.h'}:
            assert sha256((ROOT/name).read_bytes()).hexdigest() == inputs[name]

    unit = read('unit.json.gz', folder)
    logs = unit['logs']
    linked = read('unit.json.gz', PRIOR)['candidate-link']['linked']
    log = 'unit-final-build.log' if final else 'unit-build.log'
    for mode, pins, name in [('before',old,'prior-build.log'), ('candidate',new,log)]:
        link = unit[mode+'-link']
        assert link['engine'] == pins['engine'] and link['source_manifest'] == pins['source_manifest']
        assert link['linked'] == linked | {'libq4t_server.a':pins['server']}
        assert 'probe '+link['probe_sha256'] in logs[name]
    assert 'candidate '+link['binary'] in logs[log]
    assert unit['before-link']['probe_source'] == sha256((HERE/'probe.cpp').read_bytes()).hexdigest()
    assert link['sources'][str((HERE/'probe.cpp').relative_to(ROOT))] == unit['before-link']['probe_source']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest() == v for k,v in link['sources'].items()
               if final or k != 'tests/server_http_request_test.cpp')
    assert not logs['semantics.log'].strip()
    assert 'ingress 22 '+ingress['binary'] in logs['ingress.log']
    assert 'ready '+new['engine'] in logs['compile.log']
    assert 'warning:' not in logs['compile.log'] + logs['unit-build.log'] + logs[log] + logs['ingress.log']
    inventory = json.loads(logs['self.log'])
    assert not inventory['errors'] and inventory['inventory_current'] and inventory['mutation_checks'] == 41
    for name,source in read('drivers.json.gz', folder).items():
        compile(source,name,'exec')
    assert len(set(unit['tests'])) == (6 if final else 7)
    if final:
        case = 'http_prefixed_header_rules_preserve_the_untrusted_wire_target'
        assert '[FAIL] '+case in logs['unit.log'] and '5 passed, 1 failed, 0 skipped' in logs['unit.log']
        assert '[PASS] '+case in logs['prefix-case.log'] and '1 passed, 0 failed' in logs['prefix-case.log']
        assert 'Ran 2 tests' in logs['contracts.log'] and logs['contracts.log'].strip().endswith('OK')
        assert not logs['spec-check.log'].strip()
    else:
        assert '7 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] + logs.get('prefix-case.log','') for k in unit['tests'])

    before, after = unit['before'], unit['candidate']
    assert before[-1] == dict(batches=5,calls=5) and after[-1] == dict(batches=1,calls=1)
    cases = ['create','retry','lookup','no-key','new-key','conflict']
    assert [r['case'] for r in before[:-1]] == [r['case'] for r in after[:-1]] == cases
    assert [r['status'] for r in before[:-1]] == [200,200,400,200,200,200]
    assert [r['status'] for r in after[:-1]] == [200,200,200,409,409,409]
    assert not any(r['key_parsed'] for r in before[:-1])
    assert all(r['key_parsed'] == (i != 3) for i,r in enumerate(after[:-1]))
    assert after[0]['id'] == after[1]['id'] == after[2]['id'] and after[0]['id'].startswith('batch_')
    assert [r['code'] for r in after[3:-1]] == ['stored_write_outcome_unknown']*2+['idempotency_key_conflict']


def clients():
    missed = read('attempts.json.gz', BASE)
    first = missed['first']
    assert '[FAIL] batch_api_concurrent_key_owns_one_job_and_one_result' in first['unit.log']
    assert 'object_revision_conflict' in first['unit.log']
    assert '[FAIL] evals_lookup_does_not_reopen_the_original_input_file' in first['eval.log']
    assert '400 q4t_replay_only requires true and Idempotency-Key' in missed['tls']['network.log']
    assert missed['sdk_lease']['status'] == 'COMMAND_FAILED'
    c = read('clients.json.gz')
    unit = read('unit.json.gz')
    assert c['initial_link']['binary'] in unit['logs']['unit-build.log']
    assert c['host']['engine'] == unit['candidate-link']['engine']
    assert c['host']['linked'] == unit['candidate-link']['linked']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in c['host']['sources'].items())
    assert c['client_lease']['status'] == 'COMPLETED' and c['model_starts'] == 0 and c['closed']
    assert c['log'].strip().endswith('OK') and 'Ran 2 tests' in c['log']
    assert c['native_node']['status'] == 'PASS'
    calls = c['native_node']['requests']
    assert len(calls)==24 and all(r['path'].startswith('/batch-test/v1/') for r in calls)
    assert [r['response']['error']['code'] for r in calls if r['status']==409] == [
        'stored_write_outcome_unknown','idempotency_key_conflict']
    assert c['first']['id'] == c['done']['id'] and c['done']['status'] == 'completed'
    assert c['listed']['data'] == [c['done']]
    assert set(c['lookup']) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                                'node-6.34.0','node-7.47.0'}
    for key, r in c['lookup'].items():
        assert r == dict(version=key.split('-')[1], calls=2, batch=c['done']['id'], foreign=409)


def business(folder, live):
    wire = read('wire.json.gz', folder)
    prefix = folder == HERE
    data = live['business']
    assert data['status'] == 'PASS' and data['model_pid'] == live['pid']
    assert data['answers'] == (dict(batch='42', chat='42', response='42') if prefix else dict(batch='42', other='42'))
    calls = {r['name']: r for r in data['requests']}
    assert len(calls) == len(data['requests']) == (19 if prefix else 25)

    def get(name, ext='.wire'):
        return json.loads(wire[name+ext])

    errors = {k:(409, 'stored_write_outcome_unknown') for k in ('new-key-retry','foreign-lookup')}
    if prefix:
        errors['missing-prefix'] = 400, 'gateway_invalid_forwarding_or_prefix'
    else:
        errors.update({'no-receipt': errors['new-key-retry'], 'no-key-retry': errors['new-key-retry'],
                       'changed': (409,'idempotency_key_conflict'), 'missing-key': (400,'invalid_request'),
                       'foreign': (404,'object_not_found')})
    assert errors.keys() <= calls.keys()
    for name, row in calls.items():
        assert row['tenant'] == ('beta' if name in ('foreign','foreign-lookup','independent','chat','chat-lookup') else 'alpha')
        assert row['path'].startswith('/service/v1/' if prefix and name!='missing-prefix' else '/v1/')
        assert row['method'] == ('DELETE' if name.startswith('remove-') else 'POST' if row['bytes'] else 'GET')
        if not name.startswith('upload-'):
            assert row['bytes'] == len(wire.get(name+'.request','').encode())
        assert row['body_consumed'] == bool(wire[name+'.wire']) == (name not in ('create','evaluate'))
        if name in errors:
            status, code = errors[name]
            assert row['status'] == status and get(name)['error']['code'] == code
            if status == 409:
                assert row['should_retry'] == 'false'
        else:
            assert row['status'] == (201 if name in ('definition','evaluate','eval') else 200)
    info = get('capabilities')['batches']['creation_receipt']
    assert info['retention_seconds'] == 86400 and info['header'] == 'Idempotency-Key'
    assert info['lookup_value'] is True and info['lookup_field'] == 'q4t_replay_only'
    assert info['replay'] == 'current_resource'
    assert calls['new-key-retry']['retry'] == 1 and calls['new-key-retry']['test_key'] == 'other'
    for original, recovery in [('create','lookup'), ('create','final'), ('create','foreign-lookup')] + (
            [('chat','chat-lookup'), ('response','response-lookup'), ('eval','eval-lookup')] if prefix
            else [('evaluate','graded0')]):
        assert calls[original]['test_key'] and calls[original]['test_key'] == calls[recovery]['test_key']
        assert calls[original]['path'] == calls[recovery]['path']
        assert get(recovery,'.request') == dict(get(original,'.request'),q4t_replay_only=True)
    assert calls['retry']['retry'] == 1 and calls['retry']['test_key'] == calls['create']['test_key'] == 'job'
    assert get('retry','.request') == get('create','.request')
    done = get('poll1')
    assert get('lookup')['input_file_id'] == get('upload-batch')['id'] == get('create','.request')['input_file_id']
    assert done['id'] == get('lookup')['id'] == get('poll0')['id']
    assert done['status'] == 'completed' and done['request_counts'] == dict(total=1,completed=1,failed=0)
    assert done == get('retry') == get('final') and get('list')['data'] == [done]
    output = get('output')
    assert output['custom_id'] == 'check-42' and output['response']['status_code'] == 200
    answer = output['response']['body']
    assert answer['choices'][0]['message']['content'].strip() == '42'
    assert answer['usage']['total_tokens'] == done['usage']['total_tokens'] == 88
    if prefix:
        for k, field in [('chat','choices'), ('response','output')]:
            assert get(k)['id'] == get(k+'-lookup')['id'] and get(k)[field] == get(k+'-lookup')[field]
        assert get('chat')['choices'][0]['message']['content'].strip() == '42'
        assert [part['text'].strip() for row in get('response')['output'] if row['type']=='message'
                for part in row['content'] if part['type']=='output_text'] == ['42']
        assert get('eval') == get('eval-lookup')
    else:
        assert calls['no-key-retry']['retry'] == 1 and not calls['no-key-retry']['test_key']
        assert get('remove-source')['deleted'] and get('remove-eval')['deleted']
        assert get('graded0')['result_counts'] == dict(total=1, passed=1, failed=0, errored=0)
        item, = get('items')['data']
        assert item['run_id'] == get('graded0')['id'] and item['sample']['output'][0]['content'].strip() == '42'
        assert get('independent')['choices'][0]['message']['content'].strip() == '42'
    rows = data['observations']
    expected = [0,1,1,2,2,3,3] if prefix else [0,1,1,1,2]
    assert [r['label'] for r in rows] == ['baseline','completed','replayed'] + (
        ['answered','chat-recovered','saved'] if prefix else ['graded']) + ['complete']
    for r,n in zip(rows,expected,strict=True):
        assert (r['prompt'],r['generated'],r['charged'],r['online']) == (85*n,3*n,88*(n>0),88*(n>=2))
        assert not r['reserved'] and all(not r['batches'][k] for k in ('owned','active','errors','reserved_result_bytes'))
        assert r['optional'] == rows[0]['optional'] and r['limit'] == 20480 << 20


if __name__ == '__main__':
    for folder in BASE, HERE:
        evidence = read('observation.json.gz', folder)
        build(folder, evidence['after'])
        service(evidence, folder)
        business(folder, evidence['after'])
    clients()
    print('Verified Batch receipt publication, six SDK versions, 25 direct and 19 prefixed native TLS calls on Thor')
