"""Verify the delete counter, denial, readback and cleanup without a model."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-chat-creation-history-20261217'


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
    assert len(queries)==lease['nvml_session']['completed_queries']==45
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
    changed = {'src/server/'+s+'.cpp' for s in ('chat_capabilities','chat_http','conversation_api','http_request')}
    assert len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}==changed
    assert new['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(new['objects'])==11 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest()==after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    ingress = read('ingress.json.gz')
    assert live['ingress']==ingress['binary']!=ingress['prior']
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
    assert len(set(unit['tests']))==25 and '25 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert 'chat_storage_retried_delete_never_erases_a_replacement' in unit['tests']
    assert 'http_stored_chat_delete_preserves_only_unambiguous_retry_counts' in unit['tests']
    assert {'conversation_delete_retry_is_checked_before_opening_storage',
            'conversation_delete_retry_preserves_reattached_item_and_new_revision',
            'http_conversation_delete_retries_preserve_counts_for_both_routes'} <= set(unit['tests'])
    assert unit['before'] == 'DELETE 0 0 200 DELETE 1 0 200 item 404 DELETE 1 0 200 conversation 404'.split()
    retry = 'DELETE 1 1 409 stored_write_outcome_unknown'
    assert unit['after'] == f'DELETE 0 0 200 {retry} item 200 {retry} conversation 200'.split()
    assert logs['compile.log'].rstrip().endswith('ready '+new['engine'])
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+ingress['binary'])
    assert 'all input checks passed' in logs['preflight.log']
    assert all('warning:' not in logs[name] for name in
               ('compile.log', 'ingress.log', 'link-units.log', 'link-candidate.log', 'link-baseline.log'))
    assert unit['failure_mode']=='775' and 'probe failed' in logs['after-nonprivate.log']
    assert all(unit['initial_build_errors'].values()) and "KeyError: 'const'" in logs['initial-contract.log']
    assert json.loads(logs['initial-inventory.log'])['errors']


def contracts():
    import re
    unit = read('unit.json.gz')
    reports = unit['contracts']
    assert reports['check----check.log']==''
    source = json.loads(reports['check----self-check.log'])
    assert source['inventory_current'] and not source['errors'] and source['mutation_checks']==41
    assert len(reports)==len(unit['jobs'])==9
    count = 0
    for command in unit['jobs']:
        test = Path(command[-1])
        log = reports['check-'+test.parent.name+'-'+test.name+'.log']
        if test.suffix == '.py':
            assert log.rstrip().endswith('OK')
            count += int(re.search(r'Ran (\d+) tests', log)[1])
    assert count == 138
    for file in ['serve-openapi-v1.json', 'serve-openapi-bundle-v1.json']:
        paths = read(file, ROOT/'docs')['paths']
        for route in ['/v1/chat/completions/{completion_id}', '/v1/conversations/{conversation_id}',
                      '/v1/conversations/{conversation_id}/items/{item_id}']:
            op = paths[route]['delete']
            header, = [p for p in op['parameters'] if p['name']=='X-Stainless-Retry-Count']
            assert header['in']=='header' and not header['required']
            assert header['schema']==dict(type='integer', minimum=0, maximum=2**32-1)
            assert op['responses']['409']['headers']['X-Should-Retry']['schema']['enum']==['false']


def business(live):
    result = live['business']
    assert result['model_pid'] == live['pid'] and result['sdk']=='2.8.1' and result['status']=='PASS'
    assert result['sdk_attempts']=={op: dict(counts=[0, 1], exception='ConflictError')
                                    for op in ('item', 'conversation')}
    wire, sent = read('wire.json.gz'), read('requests.json.gz')
    assert len(wire)==19 and len(sent)==6
    assert not any(x in str([wire, sent]) for x in ('Bearer ', 'cancel_token', 'gateway_token'))
    bodies = {name.removesuffix('.wire'): json.loads(raw) for name, raw in wire.items()}
    requests = {name.removesuffix('.request'): json.loads(raw) for name, raw in sent.items()}
    created = bodies['create']
    cid = created['id']
    saved, = bodies['append']['data']
    iid = saved['id']
    root = '/v1/conversations'
    path = root+'/'+cid
    items = path+'/items'
    item = items+'/'+iid
    generations = '/v1/responses'
    expected = [
        ('capabilities','GET','/v1/capabilities',200), ('create','POST',root,200),
        ('tool','POST',generations,200), ('append','POST',items,200),
        ('erase-item','DELETE',item,200), ('missing-item','GET',item,404),
        ('reattach','POST',items,200), ('retry-item','DELETE',item,409),
        ('kept-item','GET',item,200), ('foreign','GET',item,404),
        ('update','POST',path,200), ('retry-conversation','DELETE',path,409),
        ('kept-conversation','GET',path,200), ('answer','POST',generations,200),
        ('history','GET',items,200), ('fresh-item','DELETE',item,200),
        ('gone-item','GET',item,404), ('fresh-conversation','DELETE',path,200),
        ('gone-conversation','GET',path,404)]
    assert set(sent)=={name+'.request' for name,method,_,_ in expected if method=='POST'}
    for row, (name, method, url, status) in zip(result['requests'], expected, strict=True):
        count = ['0'] if name in ('erase-item', 'fresh-item') else ['1'] if status==409 else []
        assert row == dict(name=name, method=method, status=status, count=count, path=url,
                           tenant='beta' if name=='foreign' else 'alpha',
                           retry=['false'] if status==409 else [])
        if status==404:
            assert bodies[name]['error']['code']=='object_not_found'
        if status==409:
            assert bodies[name]['error']['code']=='stored_write_outcome_unknown'
    assert bodies['capabilities']['conversations']['delete_retry'] == dict(
        header='X-Stainless-Retry-Count', operations=['delete','item_delete'],
        positive_count_status=409, code='stored_write_outcome_unknown', automatic_retry=False)
    assert created['metadata']==requests['create']['metadata']=={'stage': 'initial'}
    assert created==bodies['erase-item']
    assert requests['reattach']==dict(items=[dict(type='item_reference', id=iid)])
    assert bodies['reattach']['data']==[saved] and bodies['kept-item']==saved
    assert requests['update']==dict(metadata={'stage':'later'})
    assert bodies['update']==dict(created, **requests['update'])==bodies['kept-conversation']==bodies['fresh-item']
    assert bodies['fresh-conversation']==dict(id=cid, deleted=True, object='conversation.deleted')
    source = (HERE.parent/'serve-combined-delivery-20261217/issued.json').read_bytes()
    assert result['record_sha256']==sha256(source).hexdigest() and result['tool_reads']==1
    assert result['revision']==json.loads(source)['publication']['publication_revision']==794
    for index, label in enumerate(('tool','answer')):
        req, res = requests[label], bodies[label]
        assert req['conversation']==cid and req['store'] and req['temperature']==0
        assert '794' not in req['instructions']+req['input']+json.dumps(req['tools'])
        assert 'previous_response_id' not in req and res['usage']['output_tokens']>0
        assert res['status']=='completed' and 'id='+res['id']+' ' in live['trace'][index]
    call, = bodies['tool']['output']
    assert call['name']=='read_release_record' and call['type']=='function_call'
    assert json.loads(call['arguments'])=={} and call['call_id']==saved['call_id']==result['call_id']
    assert saved['type']=='function_call_output' and json.loads(saved['output'])=={'publication_revision':794}
    submitted, = requests['append']['items']
    assert saved==dict(submitted, status='completed', id=iid)
    reply, = bodies['answer']['output']
    assert requests['answer']['tool_choice']=='none' and reply['role']=='assistant'
    content, = reply['content']
    assert content['text'].strip()==result['answers']['revision']=='794'
    history = bodies['history']
    assert not history['has_more'] and len(history['data'])==5
    assert history['data'][:4:2]==[reply, saved]
    assert history['data'][3]==call
    assert [history['data'][i]['content'][0]['text'] for i in (4,1)]==[
        requests[k]['input'] for k in ('tool','answer')]


def clients():
    import sys
    sys.path.insert(0, str(ROOT))
    from tools.serve_audit import stored_write_matrix as matrix
    assert set(read('sdk.json'))=={'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                                   'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    table = matrix.with_deletes()
    assert table.encode()==(HERE/'matrix.csv').read_bytes() and len(table.splitlines())==999
    tests = (HERE/'index.log').read_text().rstrip()
    assert 'Ran 10 tests' in tests and tests.endswith('OK')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Use the normal Python interpreter')
    data = read('observation.json.gz')
    service(data)
    build(data['after'])
    contracts()
    business(data['after'])
    clients()
    print('25 native tests, 138 contract tests, 10 matrix tests, 19 Thor TLS requests and cleanup verified')
