"""Offline verification of the SDK retries, TLS responses and persisted state."""
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-metadata-memory-20261216'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
REPLAY = 'stored_write_outcome_unknown'
REFUSAL = 'stored_metadata_memory_exhausted'
CASES = {
    'python-2.8.1': ('chat', 'create'),
    'python-2.33.0': ('conversation', 'append'),
    'python-3.42.1': ('chat', 'append'),
    'python-3.55.1': ('conversation', 'read'),
    'node-6.34.0': ('chat', 'append'),
    'node-7.47.0': ('conversation', 'create', 'read'),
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
    assert set(before) == set(current) and len(current) == 1153
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    delta = {p for p, h in current.items() if before[p] != h}
    assert delta == {
        'include/q4t/server/' + k + '.h' for k in (
            'http_request', 'http_framing', 'chat_storage', 'conversation_state', 'conversation_api')
    } | {'src/server/' + k + '.cpp' for k in (
        'chat_http', 'http_request', 'chat_storage', 'conversation_state', 'conversation_api')
    } | {'src/server/stored_read.h'}
    assert set(new['changed']) == set(prior['changed']) | delta
    base = json.loads(read('registered.json.gz', PRIOR)['primary'])
    assert current == base | {k: h for k, (_, h) in new['changed'].items()}
    for path, (old, h) in new['changed'].items():
        assert base.get(path) == old and digest(ROOT/path) == h != old
    unit = read('unit.json.gz')
    assert unit['deps']['checked'] == 631
    assert len(new['objects']) == 177 and set(new['objects']) == set(unit['deps']['source'])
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
    for side, link, entry in [('before', prior, ingress['prior']), ('after', new, ingress['binary'])]:
        run = data[side]
        assert run['engine'] == link['engine'] and run['protocol'] == link['protocol']
        assert run['registered_engine'] == registered['engine'] == link['prior']
        assert run['manifest'] == registered['primary'] and run['ingress'] == entry
    linked = read('primary-linked.json', ISSUED)['libraries']
    build = unit['build']
    assert build['inputs'] == 1153 and build['source_manifest'] == new['source_manifest']
    assert len(build['linked']) == 14
    for k, h in build['linked'].items():
        assert h == (new['server'] if k=='libq4t_server.a' else linked[k])
    for k, h in build['test_sources'].items():
        where = HERE if k == 'entry.cpp' else ROOT/('tests' if k.endswith('_test.cpp') else 'src/server')
        assert digest(where/k) == h
    checks = unit['logs']
    assert all('warning:' not in checks[k] for k in ['native.log','ingress.log','unit-build.log'])
    assert len(set(unit['targets'])) == 60
    assert {'http_stored_write_retry_count_is_unambiguous_and_request_local',
            'stored_sdk_replay_cannot_replace_a_later_write_or_append_twice'} <= set(unit['targets'])
    assert all('[PASS] ' + n + '\n' in checks['unit.log'] for n in unit['targets'])
    assert '60 tests, 60 passed, 0 failed, 0 skipped' in checks['unit.log']
    inv = json.loads(checks['inventory.log'])
    assert inv['inventory_current'] and inv['mutation_checks'] == 41
    assert not inv['errors'] and not checks['semantics.log']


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
    assert nvml['queries']==nvml['completed_queries']==len(data['queries'])==106
    assert {q['status'] for q in data['queries']}=={'OK'}
    assert {tuple(q['pids']) for q in data['queries']}=={(),(data['before']['pid'],),(data['after']['pid'],)}
    events=data['events']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<650
    assert data['before']['pid'] != data['after']['pid']
    assert thor['cleanup']['before']['domain'] != thor['cleanup']['after']['domain']
    for side in ('before','after'):
        cleanup=thor['cleanup'][side]
        assert cleanup['child']==0 and cleanup['removed']
        run=data[side]
        assert run['status']=='PASS' and run['starts']==1 and run['model_exit']==0 and run['ports_free']
        assert run['protected_unchanged'] and len(run['protected'])==13
        assert run['protected']==data['before']['protected']
        assert sum(' event=end ' in s and ' outcome=success ' in s for s in run['trace'])==2
        assert '[q4t] shutdown complete (0 in-flight remaining)' in run['trace']
        cuda=json.loads(run['trace'][-1].split('] ',1)[1])
        assert cuda['event']=='server_destroyed'
        assert not any(cuda[k] for k in ('charged_bytes','live_bytes','pending_bytes','unknown_bytes'))
        business=run['business']
        assert business['model_pid']==run['pid'] and business['status']=='PASS' and business['mode']==side
        samples=business['observations']
        assert [x['label'] for x in samples]==['baseline','loaded','limited','continued','complete']
        for s in samples:
            assert s['ready']==200 and s['events']==samples[0]['events'] and s['hard']==24576*2**20
            assert s['headroom']==s['limit']-s['current']
            if s['label'] in ('limited','continued'):
                assert 550*2**20 < s['headroom'] < s['optional']
            else:
                assert s['limit']==20480*2**20
            worker=s['objects']
            assert worker['state']=='ready' and worker['workers_started']==1
            assert not (worker['workers_reaped'] or worker['controller_failures'] or worker['controller_recoveries'])


def business(b, fixed):
    wire = b['wire']
    rows = {r['name']:r for r in b['requests']}
    assert len(rows)==len(b['requests'])==(56 if fixed else 60)
    assert set(rows)==set(wire)
    assert len({r['headers']['x-request-id'] for r in rows.values()})==len(rows)
    body = lambda name: json.loads(wire[name])
    first = body('chat')
    conv = body('conversation')
    chat_url = '/v1/chat/completions'
    conv_url = '/v1/conversations'
    routes = dict(chat=chat_url+'/'+first['id'], conversation=conv_url+'/'+conv['id'],
                  append=conv_url+'/'+conv['id']+'/items', create=conv_url, read=conv_url+'/'+conv['id'])
    assert b['answers']==dict(chat='1 2 3 4 5 6',online='43')
    for name, answer in b['answers'].items():
        assert rows[name]['path']==chat_url and rows[name]['status']==200
        choice=body(name)['choices'][0]
        assert choice['finish_reason']=='stop' and choice['message']['content'].strip()==answer
    assert first['metadata']==conv['metadata']=={'writer':'initial'}
    assert set(b['sdk'])==set(CASES)
    for name, r in rows.items():
        assert r['tenant']==('beta' if name.endswith('-foreign') or name=='online' else 'alpha')
        assert r['method']==('GET' if r['body'] is None else 'POST')
        assert r['headers']['content-type']=='application/json'
    appended=[]
    for label, ops in CASES.items():
        sdk=b['sdk'][label]
        assert len(sdk['calls'])==len(ops)*2 and len(sdk['outcomes'])==len(ops)
        for i, op in enumerate(ops):
            prefix=label+'-'+op
            a,c=prefix+'-0',prefix+'-1'
            assert rows[a]['body']==rows[c]['body']
            for j, key in enumerate((a,c)):
                req=rows[key]
                sdk_req=sdk['calls'][2*i+j]
                assert sdk_req['case']==i and not sdk_req['key']
                assert req['path']==sdk_req['path']==routes[op]
                assert req['retry']==sdk_req['retry']==str(j)
                assert req['method']==sdk_req['method']==('GET' if op=='read' else 'POST')
                assert (req['body'] or '')==sdk_req['body']
                result=sdk_req['result']
                if not j:
                    assert req['status']==200 and result==dict(lost=True)
                else:
                    assert result==dict(status=req['status'],headers=req['headers'],body=wire[key])
            if fixed and op!='read':
                assert rows[c]['status']==409 and body(c)['error']['code']==REPLAY
                assert rows[c]['headers'].get('x-should-retry')=='false'
                assert 'retry-after' not in rows[c]['headers']
                assert sdk['outcomes'][i]==dict(status=409,code=REPLAY)
            else:
                assert rows[c]['status']==200
                ident=(body(c)['data'][0] if op=='append' else body(c))['id']
                assert sdk['outcomes'][i]==dict(status=200,id=ident)
            if op=='read':
                assert body(a)==body(c) and body(c)['id']==conv['id']
            elif op=='append':
                item=body(a)['data'][0]
                assert item['content']==[dict(type='input_text',text=label+' one record')]
                appended.append(item)
                if not fixed:
                    again=body(c)['data'][0]
                    assert again['id']!=item['id'] and again==dict(item,id=again['id'])
                    appended.append(again)
            elif op=='create':
                assert body(a)['metadata']==dict(writer=label)
                assert rows[prefix+'-saved']['path']==conv_url+'/'+body(a)['id']
                assert body(a)==body(prefix+'-saved')
                if not fixed:
                    assert body(a)['id']!=body(c)['id'] and body(c)['metadata']==body(a)['metadata']
            else:
                later, seen=prefix+'-competing',prefix+'-read'
                names=list(rows)
                assert names.index(a)<names.index(later)<names.index(c)<names.index(seen)
                assert rows[later]['path']==rows[seen]['path']==routes[op]
                assert rows[later]['status']==rows[seen]['status']==200
                assert rows[seen]['method']=='GET'
                assert json.loads(rows[a]['body'])==dict(metadata=dict(writer=label))
                assert body(a)==dict(first if op=='chat' else conv,metadata=dict(writer=label))
                change=dict(metadata=dict(writer='later-'+label))
                assert json.loads(rows[later]['body'])==change and body(later)==dict(body(a),**change)
                assert body(seen)==body(later if fixed else a)
    assert len(appended)==(3 if fixed else 6)
    assert body('items')['data'][1:]==appended
    assert wire['items']==wire['items-final'] and not body('items')['has_more']
    assert len(body('items')['data'][0]['content'])==175
    for op in ('chat','conversation','append'):
        name=op+'-foreign'
        assert rows[name]['status']==404 and body(name)['error']['code']=='object_not_found'
        assert rows[name]['path']==routes[op] and rows[name]['retry']=='1'
    assert set(b['pressure'])=={'python-3.55.1','node-7.47.0'}
    for label,op,last in [('python-3.55.1','chat','node-6.34.0'),
                          ('node-7.47.0','conversation','node-7.47.0')]:
        sdk=b['pressure'][label]
        assert len(sdk['calls'])==(1 if fixed else 3)
        assert sdk['outcomes']==[dict(status=503,code=REFUSAL)]
        for j, call in enumerate(sdk['calls']):
            key='pressure-'+op+'-'+str(j)
            r=rows[key]
            assert r['status']==503 and body(key)['error']['code']==REFUSAL
            assert r['path']==call['path']==routes[op] and r['retry']==call['retry']==str(j)
            assert call['body']==r['body'] and json.loads(r['body'])==dict(metadata=dict(writer='after'))
            assert call['result']==dict(status=503,body=wire[key],headers=r['headers'])
            assert r['headers'].get('x-should-retry')==('false' if fixed else None)
        kept, manual, final = (op+'-'+k for k in ['unchanged','manual','persisted'])
        assert all(rows[n]['path']==routes[op] and rows[n]['status']==200 for n in (kept,manual,final))
        assert body(kept)==body(last+'-'+op+'-read')
        assert rows[manual]['retry']=='0' and body(manual)==body(final)==dict(body(kept),metadata=dict(writer='approved'))


def gateways():
    proxy=read('gateway.json.gz')
    assert proxy['exit']['status']=='COMPLETED' and proxy['exit']['child_returncode']==0
    assert proxy['exit']['nvml_session']['status']=='OK' and proxy['exit']['nvml_session']['worker_reaped']
    assert 'Ran 11 tests' in proxy['contract'] and proxy['contract'].strip().endswith('OK')
    assert 'Ran 2 tests' in proxy['log'] and proxy['log'].strip().endswith('OK')
    native,nginx=(proxy['rows'][k] for k in ('native','nginx'))
    assert nginx['sha256']=='38c84d74ea5e54b177afba3926a4a60d9597e648e01e5c11401791d6f8a64ace'
    assert native['sha256']==read('ingress.json.gz')['binary']
    rows=native['cases']
    assert rows==nginx['cases'] and len(rows)==17
    for i, r in enumerate(rows):
        assert r['status']==(200 if i<12 else 400)
        expected=['2'] if i<8 and i%2==0 else []
        assert r['received']==([[r['method'],r['path'],expected]] if i<12 else [])
    defaults=read('defaults.json.gz')
    assert set(defaults)==set(CASES)
    for row in defaults.values():
        assert [(c['case'],c['retry']) for c in row['calls']]==[
            (0,'0'),(0,'1'),(1,'0'),(1,'1'),(2,'0'),(2,'1'),(3,'0')]
        assert [c['status'] for c in row['outcomes']]==[200,200,200,504]
        assert row['calls'][-1]['result']['headers']['x-should-retry']=='false'
    clean=read('clean-host.json.gz')
    assert 'FileNotFoundError' in clean['previous'] and 'Ran 0 tests' in clean['previous']
    for key,final_status in [('portable','OK (skipped=3)'),('with-nginx','OK')]:
        assert 'Ran 12 tests' in clean[key] and clean[key].strip().endswith(final_status)
        assert 'test_stored_write_and_agent_headers_are_scoped_in_both_configs' in clean[key]
    keys=read('agent-headers.json.gz')
    assert 'Ran 12 tests' in keys['contract'] and keys['contract'].strip().endswith('OK')
    runs=keys['observations']
    for name,record in runs.items():
        lease=record['lease']
        ok=name=='proxy-final-02'
        assert lease['status']==('COMPLETED' if ok else 'COMMAND_FAILED')
        assert lease['child_returncode']==(0 if ok else 1)
        assert lease['nvml_session']['status']=='OK' and lease['nvml_session']['worker_reaped']
    assert 'FAILED (failures=2)' in runs['key-before']['output']
    assert "AttributeError: 'RoundTrip' object has no attribute 'output'" in runs['proxy-final']['output']
    assert runs['proxy-final-02']['output'].count('Ran 1 test')==2
    assert runs['proxy-final-02']['output'].strip().endswith('OK')
    original=keys['baseline']
    final=keys['managed']
    assert original['native']['sha256']==native['sha256']
    assert original['nginx']['sha256']==final['key_proxy']['sha256']==nginx['sha256']
    assert final['proxy']==nginx
    assert final['key_proxy']['cases']==original['native']['cases']
    assert len(original['nginx']['cases'])==len(original['native']['cases'])==9
    for i, row in enumerate(original['native']['cases']):
        old=original['nginx']['cases'][i]
        assert row['status']==old['status']==200
        assert old==dict(row,received=[[row['method'],row['path'],[]]])
        wanted=['q4t-project-event-03'] if i in (0,2) else []
        assert row['received']==[[row['method'],row['path'],wanted]]


def main():
    data=read('observation.json.gz')
    sources(data)
    resources(data)
    gateways()
    business(data['before']['business'],False)
    live=data['after']['business']
    business(live,True)
    for name in [label+'-'+op+'-1' for label,ops in CASES.items() for op in ops]+[
        'items-final','chat-persisted','conversation-persisted','chat-foreign',
        'conversation-foreign','append-foreign','pressure-chat-0','pressure-conversation-0']:
        bad=deepcopy(live)
        bad['wire'][name]=bad['wire']['online']
        try:
            business(bad,True)
        except (AssertionError,KeyError):
            continue
        raise ValueError('Unexpected replacement accepted: '+name)
    print('PASS 60 host tests, six SDKs, 116 TLS requests, 11 duplicate writes stopped, '
          '52 matched gateway cases, 21 negative checks.')


if __name__=='__main__':
    main()
