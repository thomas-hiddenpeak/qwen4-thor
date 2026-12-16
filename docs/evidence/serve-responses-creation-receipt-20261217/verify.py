"""Verify durable Responses creation receipts against original Thor replies."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-response-creation-replay-20261217'
INGRESS = HERE
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'response_creation_outcome_unknown'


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
    assert delta == {'include/q4t/server/'+k+'.h' for k in (
        'responses_api','responses_execution','responses_state','stored_write','http_response')} | {
        'src/server/'+k+'.cpp' for k in ('chat_capabilities','chat_generation','chat_http',
          'http_request','responses_api','responses_state','stored_write')}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 318 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 28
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
    assert set(build['test_sources']) == {'entry.cpp', 'server_responses_api_test.cpp',
        'server_chat_storage_test.cpp',
        'server_chat_capabilities_test.cpp', 'server_http_request_test.cpp', 'object_store.cpp',
        'object_worker.cpp', 'object_retention.cpp', 'file_document_worker.cpp'}
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/(
            'tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    logs = unit['logs']
    for k, h in [('native', new['engine']), ('ingress', ingress['binary']), ('compile2', build['sha256']),
                 ('compile', unit['initial']['sha256'])]:
        log = logs[k+'.log']
        assert h in log and 'warning:' not in log
    initial = unit['initial']
    assert initial['linked']==build['linked'] and initial['source_manifest']==build['source_manifest']
    # The initial quota test used two slots, leaving none for the two final items.
    # Check the complete first source, including all 20 reused passing cases.
    name='server_responses_api_test.cpp'
    t=(ROOT/'tests'/name).read_text()
    t=t[:t.index('Q4T_TEST(responses_creation_receipt_survives_lost_worker_ack)')]+t[t.index('Q4T_TEST(responses_beta_selector'):]
    t=t[:t.index('  // A completed turn publishes')]+t[t.index('  f.options.max_client_objects = 4;'):]
    t=t.replace('f.options.max_client_objects = 4;', 'f.options.max_client_objects = 2;',1)
    t=t.replace('run.Begin(&wire).code == "object_quota_exceeded"', '!run.Begin(&wire).ok()',1)
    t=t.replace('#include "q4t/server/grammar_process.h"\n','')
    assert initial['test_sources']==build['test_sources']|{name:sha256(t.encode()).hexdigest()}
    first=logs['contracts.log']
    corrected=logs['corrected.log']
    assert '21 tests, 20 passed, 1 failed, 0 skipped' in first
    assert '[FAIL] responses_creation_receipt_atomic_admission_and_race' in first
    assert 'object_quota_exceeded: Transaction exceeds storage quota' in first
    assert '2 tests, 2 passed, 0 failed, 0 skipped' in corrected
    tested=[l.split()[1] for l in (first+corrected).splitlines() if l.startswith('[PASS] ')]
    assert sorted(tested)==sorted(unit['targets']) and len(set(tested))==22
    assert set(unit['corrected'])=={'responses_creation_receipt_atomic_admission_and_race',
                                    'responses_creation_receipt_survives_lost_worker_ack'}
    assert all('[PASS] '+name in corrected for name in unit['corrected'])
    assert {'responses_creation_retry_checks_original_envelope_before_state',
            'responses_creation_receipt_reopens_and_never_recreates_deleted',
            'http_stored_write_key_is_bounded_and_scoped_to_mutations',
            'chat_capabilities_native_responses_state_and_recovery'}<=set(tested)
    for suite,n in [('history_association',22),('stored_history',13)]:
        assert f'Ran {n} tests' in logs[suite+'.log'] and logs[suite+'.log'].strip().endswith('OK')
    inv = json.loads(logs['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41 and not inv['errors']
    assert not logs['contract.log'] and not logs['semantics.log']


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
        rows = [v for v in run['trace'] if ' event=end ' in v]
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert list(dict.fromkeys(x['label'] for x in samples))==[
            'baseline','background-0','background-1','background-recovered',
            'sse-0','sse-1','sse-recovered','after-denials','complete']
        samples=list({x['label']:x for x in samples}.values())
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            assert not s['body'] and s['optional']==samples[0]['optional']
            assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


            assert not any(s['jobs'][key] for key in (
                'owned','queued','running','uncertain','input_bytes','input_reserved_bytes'))
        assert len(rows)==3
        assert sum('released=1 outcome=success reason=completed' in row for row in rows)==3


def business(b):
    path='/v1/responses'
    requests={r['name']:r for r in b['requests']}
    assert len(requests)==len(b['requests'])==27 and requests.keys()==b['wire'].keys()
    assert b['answers']=={'background':'42','sse':'42','stateless':'42'}
    seen=set()
    def check(name,status=200,tenant='alpha',route=path,method='POST',key=None,retry=None,stream=False):
        r=requests[name]
        assert r['status']==status and r['tenant']==tenant and r['path']==route
        assert r['method']==method and r['stored']==key and r['retry']==retry
        assert r['headers']['content-type'].startswith('text/event-stream' if stream else 'application/json')
        if status==409:
            assert r['headers']['x-should-retry']=='false' and 'retry-after' not in r['headers']
        seen.add(name)
        raw=b['wire'][name]
        return raw if stream else json.loads(raw)
    def body(name):
        return json.loads(requests[name]['body'])
    caps=check('capabilities',route='/v1/capabilities',method='GET')['responses']
    assert caps['creation_retry']['code']==DENIAL
    assert caps['creation_receipt']==dict(header='Idempotency-Key',requires_store=True,
        lookup_field='q4t_replay_only',lookup_value=True,retention_seconds=86400,
        match='same_client_key_target_and_body',recovery='retrieve_original_resource_or_stream',
        missing_receipt='stored_write_outcome_unknown')
    def complete(d):
        assert d['status']=='completed' and d['id'].startswith('resp_')
        assert d['usage']['input_tokens']==85 and d['usage']['output_tokens']==3
        assert ''.join(p['text'] for item in d['output'] if item['type']=='message'
                       for p in item['content'] if p['type']=='output_text').strip()=='42'
    base=dict(model='qwen3.8-flash-next',input='What is 17 plus 25? Reply with just the number.',
              temperature=0,reasoning={'effort':'none'},max_output_tokens=32)
    bg=dict(base,background=True,stream=False)
    sse=dict(base,stream=True,stream_options={'include_obfuscation':False})
    assert len(set(b['ids'].values()))==2
    for label,sdk,original in [('background','python-3.55.1',bg),('sse','node-7.47.0',sse)]:
        rid=b['ids'][label]
        assert b['sdk'][label]==dict(sdk=sdk,attempts=['0','1'],id=rid,text='42',status='completed')
        resource=path+'/'+rid
        detail=check(label+'-detail',route=resource,method='GET')
        assert detail['id']==rid and detail['store']
        complete(detail)
        receipt='receipt-'+sdk.split('-')[0]
        replies=[]
        for suffix,retry in [('0','0'),('1','1'),('explicit',None)]:
            name=label+'-'+suffix
            replies.append(check(name,key=receipt,retry=retry,stream=label=='sse'))
            assert body(name)==(dict(original,q4t_replay_only=True) if retry is None else original)
        if label=='background':
            polls=[check('poll-'+str(i),route=resource,method='GET') for i in range(3)]
            assert all(r['id']==rid for r in [replies[0],*polls])
            assert [r['status'] for r in [replies[0],*polls]]==['queued','in_progress','in_progress','completed']
            assert polls[-1]==detail==replies[1]==replies[2]
            assert check('unmarked',key=receipt)==detail and body('unmarked')==bg
        else:
            assert replies[0]==replies[1]==replies[2]
            events=[json.loads(x[6:]) for x in replies[0].splitlines() if x.startswith('data: ')]
            assert [x['sequence_number'] for x in events]==list(range(10))
            assert events[0]['type']=='response.created' and events[-1]['type']=='response.completed'
            assert sum(e['type']=='response.completed' for e in events)==1
            assert events[0]['response']['id']==events[-1]['response']['id']==rid
            assert all('obfuscation' not in e for e in events)
            assert ''.join(e['delta'] for e in events if e['type']=='response.output_text.delta').strip()=='42'
            complete(events[-1]['response'])
            assert events[-1]['response']['output']==detail['output']
    key='receipt-python'
    lookup=dict(bg,q4t_replay_only=True)
    unknown='stored_write_outcome_unknown'
    conflict='idempotency_key_conflict'
    for name,code,request,options in [
        ('other-client',unknown,lookup,dict(tenant='beta',key=key)),
        ('missing',unknown,lookup,dict(key='absent')),
        ('marked-missing',unknown,bg,dict(route=path+'?beta=true',retry='1',key='absent')),
        ('change',conflict,dict(bg,input='Changed'),dict(key=key,retry='1')),
        ('cross-target',conflict,{},dict(key=key,route='/v1/conversations')),
        ('unkeyed',DENIAL,bg,dict(retry='1'))]:
        denied=check(name,409,**options)
        assert set(denied)=={'error'} and denied['error']['code']==code and body(name)==request
        assert all(rid not in str(denied) for rid in b['ids'].values())
    for name,field,identity,expected in [
        ('stripped','q4t_replay_only',None,lookup),
        ('false','q4t_replay_only',key,dict(bg,q4t_replay_only=False)),
        ('no-store','store','private',dict(base,store=False))]:
        assert check(name,400,key=identity)['error']['param']==field and body(name)==expected
    rid=b['ids']['background']
    assert check('foreign',404,'beta',path+'/'+rid,'GET')['error']['code']=='object_not_found'
    assert check('remove',route=path+'/'+rid,method='DELETE')==dict(id=rid,object='response.deleted',deleted=True)
    for name,req in [('removed-lookup',lookup),('removed-post',bg)]:
        assert check(name,404,key=key)['error']['code']=='object_not_found' and body(name)==req
    plain=check('stateless',retry='1')
    assert plain['id'] not in b['ids'].values() and body('stateless')==dict(base,store=False)
    complete(plain)
    assert seen==set(requests)
    assert [(x['prompt'],x['generated']) for x in b['observations']]==[
        (85*i,3*i) for i in [0,1,1,1,2,2,2,2,3]]


def main():
    assert __debug__
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    live=data['after']['business']
    business(live)
    def reject(mutate):
        bad=deepcopy(live)
        mutate(bad)
        try:
            business(bad)
        except (AssertionError,KeyError,IndexError):
            return
        raise AssertionError('Corrupt evidence accepted')
    for name in live['wire']:
        reject(lambda b: b['wire'].update({name:'{}'}))
    def event(b,name):
        return next(x for x in b['requests'] if x['name']==name)
    reject(lambda b: event(b,'change')['headers'].pop('x-should-retry'))
    reject(lambda b: event(b,'background-1').update(retry='0'))
    reject(lambda b: event(b,'sse-1').update(stored=None))
    reject(lambda b: b['observations'][6].update(generated=9))
    reject(lambda b: b['sdk']['background']['attempts'].append('2'))
    reject(lambda b: b['sdk']['sse'].update(id=b['ids']['background']))
    print('PASS 22 native cases, 35 protocol tests, 27 TLS requests, 3 generations, 33 negative checks.')


if __name__=='__main__':
    main()
