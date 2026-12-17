"""Verify the delete counter, denial, readback and cleanup without a model."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-chat-incarnation-20261217'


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
    changed = {'src/server/'+s+'.cpp' for s in ('chat_http','chat_storage','http_request')}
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
    assert len(set(unit['tests']))==18 and '18 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert 'chat_storage_retried_delete_never_erases_a_replacement' in unit['tests']
    assert 'http_stored_chat_delete_preserves_only_unambiguous_retry_counts' in unit['tests']
    assert unit['before'] == '0 0 200 1 0 200 read 404 object_not_found'.split()
    assert unit['after'] == ('0 0 200 1 1 409 stored_write_outcome_unknown '
                             'read 200 replacement').split()
    assert not any('warning:' in log for log in logs.values())


def business(live):
    result = live['business']
    assert result['model_pid'] == live['pid']
    assert result['status'] == 'PASS'
    assert result['sdk'] == '2.8.1' and result['sdk_exception'] == 'ConflictError'
    assert result['answers'] == {'create-a': '42', 'create-b': '43'}
    expected = [
        ('create-a', 'POST', 200, []), ('erase-a', 'DELETE', 200, ['0']),
        ('missing', 'GET', 404, []), ('create-b', 'POST', 200, []),
        ('sdk-retry', 'DELETE', 409, ['1']), ('kept', 'GET', 200, []),
        ('foreign', 'GET', 404, []), ('erase-b', 'DELETE', 200, ['0']),
        ('gone', 'GET', 404, [])]
    wire = read('wire.json.gz')
    assert len(wire) == 11 and not any(x in str(wire) for x in
        ('Bearer ', 'cancel_token', 'gateway_token'))
    cid = 'chatcmpl-delete-retry-thor'
    root = '/v1/chat/completions'
    for row, spec in zip(result['requests'], expected, strict=True):
        name, method, status, count = spec
        assert row == dict(name=name, method=method, status=status, count=count,
                           path=root if method == 'POST' else root+'/'+cid,
                           tenant='beta' if name == 'foreign' else 'alpha',
                           retry=['false'] if status == 409 else [])
        body = json.loads(wire[name+'.wire'])
        if method == 'POST':
            payload = json.loads(wire[name+'.request'])
            assert payload['store'] is True and payload['request_id'] == body['id'] == cid
            assert payload['metadata'] == body['metadata'] == dict(test=name)
            assert payload['temperature'] == 0 and payload['seed'] == 42
            question = '17 + 25' if name == 'create-a' else '19 + 24'
            assert question in payload['messages'][0]['content']
            assert body['choices'][0]['finish_reason'] == 'stop'
            assert body['choices'][0]['message']['content'].strip() == result['answers'][name]
        elif status == 404:
            assert body['error']['code'] == 'object_not_found'
        elif status == 409:
            assert body['error']['code'] == 'stored_write_outcome_unknown'
        elif method == 'DELETE':
            assert body == dict(id=cid, deleted=True, object='chat.completion.deleted')
        else:
            assert name == 'kept' and body == json.loads(wire['create-b.wire'])


def clients():
    rows = read('sdk.json')
    assert set(rows) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                         'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for name, row in rows.items():
        lang, version = name.split('-')
        assert row['version'] == version
        modes = ['sync', 'async'] if lang == 'python' else ['node']
        assert row['reports'] == {mode: dict(lost=['0','1'], conflict=['0'])
                                  for mode in modes}


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Verification requires the normal Python interpreter')
    data = read('observation.json.gz')
    service(data)
    build(data['after'])
    business(data['after'])
    clients()
    print('18 native tests, 20 simulated SDK cases, 9 TLS requests, 2 generations, rev794 unchanged')
