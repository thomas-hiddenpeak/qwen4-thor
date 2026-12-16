"""Verify durable Chat creation receipts against original Thor replies."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-durable-response-cancel-20261217'
INGRESS = HERE
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'stored_write_outcome_unknown'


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
    assert set(before) == set(current) and len(current) == 1156
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before.get(p) != h}

    assert delta == {'include/q4t/server/chat_storage.h',
                     'include/q4t/server/responses_item_shape.h'} | {
        'src/server/'+k+'.cpp' for k in ('chat_capabilities', 'chat_generation',
        'chat_http', 'chat_storage', 'http_request', 'responses_input', 'responses_item_shape')}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 451 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 410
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
    assert build['inputs'] == 1156 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    assert set(build['test_sources']) == {'entry.cpp',
        'server_chat_storage_test.cpp',
        'server_chat_capabilities_test.cpp', 'server_http_request_test.cpp', 'object_store.cpp',
        'object_worker.cpp', 'object_retention.cpp', 'file_document_worker.cpp'}
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/(
            'tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h

    for k in ('first','replay'):
        assert unit[k]['linked']==build['linked']
        assert unit[k]['source_manifest']==build['source_manifest']
    assert unit['replay']['test_sources']=={'replay.cpp':digest(HERE/'replay.cpp')}
    name='server_chat_storage_test.cpp'
    s=(ROOT/'tests'/name).read_text()
    old=s[:s.index('Q4T_TEST(chat_creation_stream')]+s[s.index(
        'Q4T_TEST(chat_storage_actual_creation_order_and_absolute_expiry)'):]
    assert unit['first']['test_sources']==build['test_sources']|{name:sha256(old.encode()).hexdigest()}
    logs=unit['logs']
    for k,h in [('native',new['engine']),('ingress',ingress['binary']),
                ('unit-build',unit['first']['sha256']),('second-build',build['sha256']),
                ('replay-build',unit['replay']['sha256'])]:
        assert h in logs[k+'.log'] and 'warning:' not in logs[k+'.log']
    tests=set()
    for k,n in [('first',4),('second',46)]:
        log=logs[k+'.log']
        assert log.strip().endswith(f'{n} tests, {n} passed, 0 failed, 0 skipped')
        names=[l.split()[1] for l in log.splitlines() if l.startswith('[PASS] ')]
        assert len(set(names))==n and tests.isdisjoint(names)
        if k=='second':
            assert sorted(names)==sorted(unit['targets'])
        tests.update(names)
    assert len(tests)==50 and len([n for n in tests if n.startswith('chat_creation_')])==6
    assert {'chat_creation_claim_survives_restart_and_id_reuse',
            'chat_creation_lost_ack_at_claim_or_completion',
            'chat_creation_duplicate_plans_grant_only_one_execution',
            'chat_creation_read_pressure_keeps_original_claim',
            'chat_creation_stream_recovers_tools_and_original_usage',
            'http_stored_write_key_is_bounded_and_scoped_to_mutations',
            'chat_capabilities_native_responses_state_and_recovery'} <= tests
    first=logs['python.log']
    assert first.count(' ... ok')==19 and 'regex.wire' in first and 'FileNotFoundError' in first
    assert 'FAILED (errors=1)' in first and 'test_real_nginx_parse' in first
    for suite,n in [('output',8),('supplement-serve_protocol-test_history_association.py',22),
                    ('supplement-serve_protocol-test_stored_history.py',13)]:
        log=logs[suite+'.log']
        assert f'Ran {n} tests' in log and log.strip().endswith('OK')
    inv=json.loads(logs['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks']==41 and not inv['errors']
    assert not logs['contract.log']
    probes=unit['offline']
    assert {r['name'] for r in probes}==set(
        'function custom stored url unicode function_call mixed audio scores refusal length multi review'.split())
    assert len(probes)==13 and sum(r['events'] for r in probes)==79
    assert 'verified 13 79' in logs['offline.log']
    assert all(len(r['source_sha256'])==len(r['wire_sha256'])==64 for r in probes)
    actual=data['after']['business']
    devices=[dict(mode=mode, **d) for mode,d in actual['sdk'].items()]
    assert len(devices)==2 and len(unit['sdk'])==10 and 'PASS 10 recorded exchanges' in logs['extra.log']
    pairs=devices+unit['sdk']
    assert {(r['sdk'],r['mode']) for r in pairs}=={
        (sdk,mode) for mode in ('json','sse') for sdk in ('python-2.8.1','python-2.33.0',
        'python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')}
    for r in pairs:
        assert r['attempts']==['0','1'] and r['status']=='completed'
        assert r['id']==actual['ids'][r['mode']] and r['text']=='42'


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
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<300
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
            'baseline','json-0','json-1','json-read','sse-0','sse-1','sse-read',
            'restrictions','tool-first','tool-recovered','answer-first','complete']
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

        assert len(rows)==6
        passed=[r for r in rows if 'released=1 outcome=success reason=completed' in r]
        assert len(passed)==len(business['ids'])==4
        assert all(' id='+item+' ' in row for row,item in zip(passed,business['ids'].values()))
        assert sum('id=unregistered event=end stage=validation seq=-1 released=0 outcome=error' in r
                   for r in rows)==2
        assert samples[-1]['started']==samples[-1]['reaped']==2 and not samples[-1]['active']


def business(b):
    path='/v1/chat/completions'
    requests={r['name']:r for r in b['requests']}
    assert len(requests)==len(b['requests'])==29 and requests.keys()==b['wire'].keys()
    assert b['answers']=={'json':'42','sse':'42','revision':'792'}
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

    caps=check('capabilities',route='/v1/capabilities',method='GET')
    assert caps['protocol_source_sha256']==read('native.json')['protocol']
    app=caps['application_state']
    assert app['stored_chat_creation_retry']['idempotency_key'] is True
    assert app['stored_chat_creation_receipt']==dict(header='Idempotency-Key',requires_store=True,
        lookup_field='q4t_replay_only',lookup_value=True,retention_seconds=86400,
        claim_before_preparation=True,replay='stored_completion',stream='reconstructed_deltas',
        missing_receipt=DENIAL)
    ids=b['ids']
    assert len(set(ids.values()))==len(ids)==4 and all(
        k.startswith('chatcmpl-auto-') for k in ids.values())
    assert all('creation_id' not in raw and 'chatop_' not in raw for raw in b['wire'].values())

    def stream_result(raw,identifier,tool=False):
        assert raw.endswith('data: [DONE]\r\n\r\n') and raw.count('[DONE]')==1
        events=[json.loads(t.removeprefix('data: ')) for t in raw.splitlines() if t and t!='data: [DONE]']
        assert all(t['id']==identifier and t['object']=='chat.completion.chunk' for t in events)
        assert len({(e['model'],e['created'],e['service_tier']) for e in events})==1
        assert not events[-1]['choices'] and events[-1]['usage']['completion_tokens']>0
        assert all(e['usage'] is None and len(e['choices'])==1 for e in events[:-1])
        choices=[e['choices'][0] for e in events[:-1]]
        assert all(c['index']==0 and c['logprobs'] is None for c in choices)
        assert all(c['finish_reason'] is None for c in choices[:-1])
        assert choices[-1]['finish_reason']==('tool_calls' if tool else 'stop')
        parts=[c['delta'] for c in choices]
        assert parts[0]['role']=='assistant'
        content=''.join(d.get('content') or '' for d in parts)
        calls=[c for d in parts for c in d.get('tool_calls',[])]
        if tool:
            assert not content and calls and {c['index'] for c in calls}=={0}
            assert [c['id'] for c in calls if 'id' in c]==[b['reads'][0]['call_id']]
            assert [c['type'] for c in calls if 'type' in c]==['function']
            assert ''.join(c['function'].get('name','') for c in calls)=='read_release_record'
            assert ''.join(c['function'].get('arguments','') for c in calls)=='{}'
        else:
            assert not calls and content=='42'
        return {k:events[-1][k] for k in ('model','created','service_tier','usage','id')}

    usage={}
    for mode,sdk in [('json','python-3.55.1'),('sse','node-7.47.0')]:
        key='receipt-'+sdk.split('-')[0]
        ident=ids[mode]
        assert b['sdk'][mode]==dict(sdk=sdk,attempts=['0','1'],status='completed',text='42',id=ident)
        detail=check(mode+'-detail',route=path+'/'+ident,method='GET')
        assert detail['id']==ident and detail['choices'][0]['message']==dict(role='assistant',content='42')
        assert detail['choices'][0]['finish_reason']=='stop'
        usage[mode+'-0']=detail['usage']
        original=body(mode+'-0')
        assert original['store'] is True and original['stream']==(mode=='sse') and 'q4t_replay_only' not in original
        for suffix in ['0','1','explicit']:
            name=mode+'-'+suffix
            lookup=suffix=='explicit'
            answer=check(name,key=key,retry=None if lookup else suffix,stream=mode=='sse')
            assert body(name)==(dict(original,q4t_replay_only=True) if lookup else original)
            if mode=='json':
                assert answer==detail
            else:
                assert all(detail[k]==v for k,v in stream_result(answer,ident).items())
    key='receipt-python'
    original=body('json-0')
    query=dict(original,q4t_replay_only=True)
    for name,expected,kw,code in [
        ('foreign-query',query,dict(key=key,tenant='beta'),DENIAL),
        ('missing',query,dict(key='absent'),DENIAL),
        ('retry-missing',original,dict(key='absent',retry='1'),DENIAL),
        ('unkeyed',original,dict(retry='2'),'stored_chat_outcome_unknown'),
        ('different',dict(original,seed=43),dict(key=key),'idempotency_key_conflict'),
        ('different-target',{},dict(route='/v1/conversations',key=key),'idempotency_key_conflict'),
        ('deleted',query,dict(key=key),DENIAL)]:
        response=check(name,status=409,**kw)
        assert set(response)=={'error'} and response['error']['code']==code
        assert body(name)==expected
    detail=path+'/'+ids['json']
    assert check('foreign',404,'beta',detail,'GET')['error']['code']=='object_not_found'
    for name,req in [('no-key',query),('no-store',dict(original,store=False)),
                     ('bad-flag',dict(original,q4t_replay_only=False))]:
        err=check(name,400,key=None if name=='no-key' else key)['error']
        assert err['param']==('store' if name=='no-store' else 'q4t_replay_only') and body(name)==req
    update=check('metadata',route=detail)
    assert check('same-post',key=key)==update and body('same-post')==original
    assert update['id']==ids['json'] and update['metadata']=={'record':'revised'}
    deleted=check('erase',route=detail,method='DELETE')
    assert deleted['deleted'] and deleted['id']==update['id']
    assert len(b['reads'])==1
    record=b['reads'][0]
    assert record['source']==dict(publication_revision=792,
        citation='[docs/evidence/serve-storage-guard-release-20261216/issued.json:L4-L6]',
        sha256=digest(ISSUED/'issued.json'))
    req=body('tool-first')
    assert req['tools'][0]['function']['strict'] and req['tool_choice']['function']['name']=='read_release_record'
    assert body('tool-lookup')==dict(req,q4t_replay_only=True)
    call=stream_result(check('tool-first',key='project-call',stream=True),ids['tool'],True)
    assert stream_result(check('tool-lookup',key='project-call',stream=True),ids['tool'],True)==call
    usage['tool-first']=call['usage']
    follow=body('answer-first')
    assert follow['messages'][:2]==req['messages'] and follow['tool_choice']=='none'
    tool=follow['messages'][2]['tool_calls'][0]
    assert tool['id']==record['call_id'] and tool['function']==dict(name='read_release_record',arguments='{}')
    result=follow['messages'][3]
    assert result['role']=='tool' and result['tool_call_id']==record['call_id']
    assert json.loads(result['content'])=={'publication_revision':792}
    assert body('answer-lookup')==dict(follow,q4t_replay_only=True)
    answer=check('answer-first',key='project-answer')
    assert answer==check('answer-lookup',key='project-answer') and answer['id']==ids['answer']
    assert answer['choices'][0]['message']['content']=='792' and answer['choices'][0]['finish_reason']=='stop'
    usage['answer-first']=answer['usage']
    listing=check('own-list',method='GET')
    assert not listing['has_more'] and len(listing['data'])==3
    assert {r['id'] for r in listing['data']}==set(ids.values())-{ids['json']}
    assert check('foreign-list',method='GET',tenant='beta')['data']==[]
    assert seen==set(requests)
    prompt=generated=0
    for row in b['observations']:
        u=usage.get(row['label'])
        if u:
            prompt+=u['prompt_tokens']
            generated+=u['completion_tokens']
            assert u['total_tokens']==u['prompt_tokens']+u['completion_tokens']
        assert row['prompt']==prompt and row['generated']==generated
    assert (prompt,generated)==(662,28)


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    original=data['after']['business']
    business(original)
    rejected=0
    def reject(change):
        nonlocal rejected
        b=deepcopy(original)
        change(b)
        try:
            business(b)
        except (AssertionError, KeyError, ValueError, IndexError):
            rejected+=1
            return
        raise AssertionError('accepted mutated record')
    def request(b,name):
        return next(r for r in b['requests'] if r['name']==name)
    for name in ('json-1','sse-1','json-explicit','sse-explicit','tool-lookup','answer-lookup'):
        reject(lambda b: request(b,name).update(stored=None))
        reject(lambda b: request(b,name).update(body='{}'))
    for name in ('missing','deleted','different','different-target','retry-missing','foreign-query','unkeyed'):
        reject(lambda b: request(b,name)['headers'].pop('x-should-retry'))
    for name in ('sse-1','tool-lookup'):
        reject(lambda b: b['wire'].update({name:b['wire'][name].replace('[DONE]','')}))
    reject(lambda b: b['reads'].append(b['reads'][0]))
    reject(lambda b: b['reads'][0].update(call_id='other'))
    reject(lambda b: b['wire'].update({'answer-lookup':b['wire']['json-1']}))
    reject(lambda b: b['wire'].update({'foreign-list':b['wire']['own-list']}))
    reject(lambda b: b['sdk']['json']['attempts'].append('2'))
    reject(lambda b: b['sdk']['sse'].update(id=b['ids']['tool']))
    for i in (2,5,7,9,11):
        reject(lambda b: b['observations'][i].update(generated=123))
    print(f'PASS 50 native, 62 Python cases, 12 SDK pairs, 29 TLS requests, '
          f'4 generations, 1 tool read, {rejected} negative checks.')


if __name__=='__main__':
    main()
