"""Verify marked Chat creation retries against the original Thor responses."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-save-memory-20261216'
INGRESS = HERE
BASE = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
DENIAL = 'stored_chat_outcome_unknown'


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
    assert delta == {'include/q4t/server/chat_storage.h',
                     'src/server/chat_generation.cpp', 'src/server/chat_storage.cpp',
                     'src/server/chat_http.cpp', 'src/server/chat_capabilities.cpp',
                     'include/q4t/server/http_response.h', 'src/server/http_response.cpp'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', BASE)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 632
    assert len(new['objects']) == 245 and set(new['objects']) == set(unit['deps']['source'])
    assert len(new['reused']) == 67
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
    assert set(build['test_sources']) == {'entry.cpp', 'server_chat_storage_test.cpp',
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
    assert sorted(tested) == sorted(unit['targets']) and len(set(tested)) == 46
    assert {'chat_storage_marked_creation_retry_does_not_repeat_generation',
            'chat_storage_initial_post_retains_error_without_automatic_retry',
            'http_stored_write_retry_count_is_unambiguous_and_request_local',
            'chat_capabilities_native_responses_state_and_recovery'} <= set(tested)
    assert '46 tests, 46 passed, 0 failed, 0 skipped' in logs['contracts.log']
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
        assert len(rows) == 10
        assert sum(' outcome=success ' in s for s in rows) == 3
        assert sum('stage=storage seq=0 released=1 outcome=success' in s for s in rows) == 2
        assert sum('stage=validation seq=-1 released=0 outcome=error ' in s for s in rows) == 7
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert [x['label'] for x in samples]==['baseline','json-0','json-1','sse-0','sse-1','after-denials','complete']
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            assert not s['body'] and s['optional']==samples[0]['optional']
            assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def business(b):
    path = '/v1/chat/completions'
    requests = {r['name']:r for r in b['requests']}
    assert len(requests)==len(b['requests'])==17 and requests.keys()==b['wire'].keys()
    def get(name, status=200, tenant='alpha', suffix='', post=False, stream=False):
        r=requests[name]
        assert r['path']==path+suffix and r['status']==status and r['tenant']==tenant
        assert r['method']==('POST' if post else 'GET')
        content='text/event-stream' if stream else 'application/json'
        assert r['headers']['content-type'].startswith(content)
        raw=b['wire'][name]
        return raw if stream else json.loads(raw)
    def answer(r, expected):
        assert len(r['choices'])==1
        c=r['choices'][0]
        assert c['finish_reason']=='stop' and c['message']['content'].strip()==expected
    def body(name):
        return json.loads(requests[name]['body'])
    assert b['answers'] == dict(json='42', sse='42', ordinary='42')
    assert requests['capabilities']['path'] == '/v1/capabilities'
    assert requests['capabilities']['status'] == 200
    state=json.loads(b['wire']['capabilities'])['application_state']
    assert state['stored_chat_creation_retry'] == dict(
        header='X-Stainless-Retry-Count', condition='positive_count_and_store_true',
        code=DENIAL, status=409, idempotency_key=False,
        action='retrieve_by_existing_identity_without_replay')
    paths = state['stored_write_receipts']['post_paths']
    assert len(paths) == 4 and path not in paths and path+'/{completion_id}' in paths

    def blocked(name, tenant='alpha', count='1'):
        r=get(name, 409, tenant=tenant, post=True)
        h=requests[name]['headers']
        assert requests[name]['retry']==count and body(name)['store'] is True
        assert h['x-should-retry']=='false' and 'retry-after' not in h
        assert set(r)=={'error'} and r['error']['code']==DENIAL and r['error']['param']=='store'
        assert r['error']['type']=='conflict_error'
        assert not any(k in r['error']['message'] for k in b['ids'].values())
        return r

    original = {}
    for key, sdk in [('json','python-3.55.1'), ('sse','node-7.47.0')]:
        first=key+'-0'
        assert b['sdk'][key]==dict(sdk=sdk, attempts=['0','1'], status=409, code=DENIAL)
        assert requests[first]['retry']=='0'
        assert requests[first]['body']==requests[key+'-1']['body']
        assert body(first)['stream'] is (key=='sse')
        assert body(first)['messages']==[dict(role='user',content='What is 6 times 7? Reply with just the number.')]
        assert body(first)['temperature']==0 and body(first)['seed']==42
        blocked(key+'-1')
        identity=b['ids'][key]
        detail=get(key+'-detail', suffix='/'+identity)
        assert detail['id']==identity and detail['model']==body(first)['model']
        answer(detail,'42')
        original[identity]=detail
        if key=='json':
            raw=get(first,post=True)
            assert raw['id']==body(first)['request_id']==identity
            assert raw['choices']==detail['choices'] and raw['usage']==detail['usage']
        else:
            assert 'request_id' not in body(first) and identity.startswith('chatcmpl-auto-')
            lines=[s for s in get(first,post=True,stream=True).splitlines() if s]
            assert lines[-1]=='data: [DONE]' and all(s.startswith('data: ') for s in lines)
            chunks=[json.loads(s[6:]) for s in lines[:-1]]
            assert all(c['id']==identity and 'error' not in c for c in chunks)
            parts=[p for c in chunks for p in c['choices']]
            assert [p['finish_reason'] for p in parts if p.get('finish_reason')]==['stop']
            assert ''.join(p['delta'].get('content') or '' for p in parts).strip()=='42'
    assert blocked('foreign-retry', 'beta', '2')==blocked('new-id-retry')==blocked('file-retry')
    assert body('foreign-retry')==body('json-0')
    assert body('file-retry')['messages'][0]['content'][0]['file']['file_id']=='file_absent'
    assert get('foreign-get',404,'beta','/'+b['ids']['json'])['error']['code']=='object_not_found'
    assert get('new-id-get',404,suffix='/'+body('new-id-retry')['request_id'])['error']['code']=='object_not_found'
    assert type(body('bad-store')['store']) is int and requests['bad-store']['retry']=='1'
    assert get('bad-store',400,post=True)['error']['param']=='store'
    assert body('duplicate')==body('json-0') and requests['duplicate']['retry'] is None
    assert get('duplicate',409,post=True)['error']['code']=='object_revision_conflict'
    assert requests['ordinary']['retry']=='1' and body('ordinary')['store'] is False
    plain=get('ordinary',post=True)
    answer(plain,'42')
    own=get('own-list')
    assert not own['has_more'] and len(own['data'])==2
    assert {v['id']:v for v in own['data']}==original and plain['id'] not in original
    assert get('foreign-list',tenant='beta')['data']==[]
    usages=[original[b['ids'][k]]['usage'] for k in ['json','sse']]+[plain['usage']]
    for key, field in [('prompt','prompt_tokens'),('generated','completion_tokens')]:
        counts=[o[key] for o in b['observations']]
        a,c,d=[v[field] for v in usages]
        assert min(a,c,d)>0 and counts==[0,a,a,a+c,a+c,a+c,a+c+d]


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
    reject(lambda b: b['requests'][2]['headers'].pop('x-should-retry'))
    reject(lambda b: b['requests'][5].update(retry='0'))
    reject(lambda b: b['observations'][4].update(generated=9))
    reject(lambda b: b['sdk']['json']['attempts'].append('2'))
    print('PASS 46 native tests, 17 TLS calls, 3 generations, 2 stored answers, 21 negative checks.')


if __name__=='__main__':
    main()
