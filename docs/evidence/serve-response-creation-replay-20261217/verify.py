"""Verify marked Responses creation retries against the original Thor responses."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-creation-replay-20261217'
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
    assert delta == {'include/q4t/server/responses_api.h', 'src/server/responses_api.cpp',
                     'src/server/chat_http.cpp', 'src/server/chat_capabilities.cpp'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 245 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 234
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
        'server_chat_capabilities_test.cpp', 'server_http_request_test.cpp', 'object_store.cpp',
        'object_worker.cpp', 'object_retention.cpp', 'file_document_worker.cpp'}
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/(
            'tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    logs = unit['logs']
    for k, h in [('native', new['engine']), ('ingress', ingress['binary']), ('compile', build['sha256'])]:
        log = logs[k+'.log']
        assert h in log and 'warning:' not in log
    tested = [l.split()[1] for l in logs['contracts.log'].splitlines() if l.startswith('[PASS] ')]
    assert sorted(tested) == sorted(unit['targets']) and len(set(tested)) == 13
    assert {'responses_creation_retry_checks_original_envelope_before_state',
            'responses_beta_selector_preserves_commands_and_read_options',
            'http_stored_write_retry_count_is_unambiguous_and_request_local',
            'chat_capabilities_native_responses_state_and_recovery'} <= set(tested)
    assert '13 tests, 13 passed, 0 failed, 0 skipped' in logs['contracts.log']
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
            'baseline','background-0','background-1','sse-0','sse-1','after-denials','complete']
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
        assert len(rows)==4
        assert sum('released=1 outcome=success reason=completed' in row for row in rows)==3
        assert sum('seq=-1 released=0 outcome=error' in row for row in rows)==1


def business(b):
    path='/v1/responses'
    requests={r['name']:r for r in b['requests']}
    assert len(requests)==len(b['requests'])==21 and requests.keys()==b['wire'].keys()
    def get(name,status=200,tenant='alpha',suffix='',post=False,stream=False,route=path):
        r=requests[name]
        assert r['status']==status and r['tenant']==tenant and r['path']==route+suffix
        assert r['method']==('POST' if post else 'GET')
        content='text/event-stream' if stream else 'application/json'
        assert r['headers']['content-type'].startswith(content)
        raw=b['wire'][name]
        return raw if stream else json.loads(raw)
    def body(name):
        return json.loads(requests[name]['body'])
    def completed(obj):
        assert obj['status']=='completed'
        assert ''.join(p['text'] for item in obj['output'] if item['type']=='message'
                       for p in item['content'] if p['type']=='output_text').strip()=='42'
        return obj['usage']
    caps=get('capabilities',route='/v1/capabilities')
    assert caps['responses']['creation_retry']==dict(
        header='X-Stainless-Retry-Count',positive_count='stateless_foreground_only',
        status=409,code=DENIAL,request_id_is_response_id=False,
        protected=['store','background','conversation','previous_response_id',
                   'prompt','tools','multi_agent','q4t_audio'])
    assert caps['application_state']['stored_chat_creation_retry']['code']=='stored_chat_outcome_unknown'
    assert b['answers']==dict(background='42',sse='42',stateless='42')
    assert len(set(b['ids'].values()))==2

    def check_retry(name,query='',count='1'):
        reply=get(name,409,post=True,suffix=query)
        r=requests[name]
        assert r['retry']==count and r['headers']['x-should-retry']=='false'
        assert 'retry-after' not in r['headers'] and set(reply)=={'error'}
        err=reply['error']
        assert err['code']==DENIAL and err['type']=='conflict_error'
        assert not any(key in err['message'] for key in b['ids'].values())
        return err

    usages=[]
    for label,sdk in [('background','python-3.55.1'),('sse','node-7.47.0')]:
        a,r=label+'-0',label+'-1'
        assert b['sdk'][label]==dict(sdk=sdk,attempts=['0','1'],status=409,code=DENIAL)
        assert requests[a]['retry']=='0' and requests[a]['body']==requests[r]['body']
        assert 'store' not in body(a) and body(a)['stream']==(label=='sse')
        assert body(a)['input']=='What is 17 plus 25? Reply with just the number.'
        assert body(a)['reasoning']=={'effort':'none'} and body(a)['temperature']==0
        check_retry(r)
        key=b['ids'][label]
        detail=get(label+'-detail',suffix='/'+key)
        assert key.startswith('resp_') and detail['id']==key and detail['store']
        assert detail['model']==body(a)['model']
        usages.append(completed(detail))
        if label=='background':
            assert body(a)['background'] is True
            queued=get(a,post=True)
            assert queued['status']=='queued' and queued['id']==key
            statuses=[]
            for i in range(5):
                poll=get('poll-'+str(i),suffix='/'+key)
                assert poll['id']==key
                statuses.append(poll['status'])
            assert set(statuses[:-1])<= {'queued','in_progress'} and statuses[-1]=='completed'
            assert 'in_progress' in statuses and poll['output']==detail['output']
        else:
            lines=get(a,post=True,stream=True).splitlines()
            events=[json.loads(s[6:]) for s in lines if s.startswith('data: ')]
            assert [e['sequence_number'] for e in events]==list(range(10))
            assert events[0]['type']=='response.created' and events[-1]['type']=='response.completed'
            assert sum(e['type']=='response.completed' for e in events)==1
            assert events[0]['response']['id']==events[-1]['response']['id']==key
            assert completed(events[-1]['response'])==detail['usage']
            assert ''.join(e['delta'] for e in events if e['type']=='response.output_text.delta').strip()=='42'
    assert get('foreign',404,'beta','/'+b['ids']['background'])['error']['code']=='object_not_found'
    assert check_retry('ephemeral','?beta=true')==check_retry('null','?%62eta=tr%75e')
    assert check_retry('conversation')==check_retry('tool',count='2')
    for k in ('ephemeral','conversation','tool','stateless'):
        assert body(k)['store'] is False
    assert body('ephemeral')['background'] and body('null')['store'] is None
    assert body('conversation')['conversation']=='conv_missing'
    assert body('tool')['tools']==[{'type':'web_search'}]
    assert get('bad-store',400,post=True)['error']['param']=='store'
    assert type(body('bad-store')['store']) is int and requests['bad-store']['retry']=='1'
    assert get('count',suffix='/input_tokens',post=True)==dict(object='response.input_tokens',input_tokens=83)
    assert requests['count']['retry']=='1'
    chat=get('chat',409,post=True,route='/v1/chat/completions')
    assert chat['error']['code']=='stored_chat_outcome_unknown' and requests['chat']['retry']=='1'
    plain=get('stateless',post=True)
    assert not plain['store'] and requests['stateless']['retry']=='1' and plain['id'] not in b['ids'].values()
    usages.append(completed(plain))
    assert len(b['observations'])==7
    for key,field in [('prompt','input_tokens'),('generated','output_tokens')]:
        a,c,d=[v[field] for v in usages]
        assert min(a,c,d)>0
        assert [o[key] for o in b['observations']]==[0,a,a,a+c,a+c,a+c,a+c+d]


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
    reject(lambda b: b['requests'][7]['headers'].pop('x-should-retry'))
    reject(lambda b: b['requests'][10].update(retry='0'))
    reject(lambda b: b['observations'][4].update(generated=9))
    reject(lambda b: b['sdk']['background']['attempts'].append('2'))
    print('PASS 13 native cases, 21 TLS requests, 3 generations, 6 Responses refusals, 25 negative checks.')


if __name__=='__main__':
    main()
