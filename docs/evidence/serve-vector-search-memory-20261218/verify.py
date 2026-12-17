"""Validate vector read admission, lease lifetime, isolated pressure and the TLS exchange."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def check_device(data):
    lease, thor = read('lease.json'), read('thor.json')
    events, queries, live = data['events'], data['queries'], data['after']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    assert thor['registered_state']==pub['desired']=='STOPPED'
    assert thor['revision']==live['registered_revision']==pub['publication_revision']==794
    assert live['registered_engine']==pub['engine'] and live['manifest']==pub['primary']
    assert len(live['protected'])==pub['protected_files']==13 and live['protected_unchanged']
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['worker_returncode']==0
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==thor['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']>0
    assert all(q['status']=='OK' and q['pids'] in ([],[live['pid']]) for q in queries)
    assert thor['lease_released'] and thor['credentials_removed'] and thor['policy_removed']
    assert not thor['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==10
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    prior = HERE.parent/'serve-vector-page-memory-20261218'
    native, old = read('native.json'), read('native.json',prior)
    assert native['prior']==old['engine'] and native['prior_server']==old['server']
    assert native['prior_protocol']==old['protocol']!=live['protocol']==native['protocol']
    assert native['engine']==live['engine']!=live['registered_engine']
    before, after = read('sources.json.gz',prior), read('sources.json.gz')
    assert len(after)==1157 and before.keys()==after.keys()
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest()==native['source_manifest']
    changed = {
        'include/q4t/server/input_snapshot.h',
        'include/q4t/server/vector_index.h',
        'include/q4t/server/vector_search.h',
        'include/q4t/server/vector_search_api.h',
        'include/q4t/server/vector_search_execution.h',
        'include/q4t/server/vector_stores.h',
        'src/server/chat_vector_search.cpp',
        'src/server/input_snapshot.cpp',
        'src/server/responses_file_search_execution.cpp',
        'src/server/vector_index.cpp',
        'src/server/vector_search_api.cpp',
        'src/server/vector_search_corpus.cpp',
        'src/server/vector_search_execution.cpp',
        'src/server/vector_search_rank.cpp',
        'src/server/vector_store_api.cpp',
        'src/server/vector_store_content.cpp',
        'src/server/vector_stores_internal.h',
    }
    assert {k for k in before if before[k]!=after[k]}==changed
    assert native['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(native['objects'])==187
    for k in changed:
        assert sha256((ROOT/k).read_bytes()).hexdigest()==after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in native['objects']
    link = read('units-link.json')
    assert link['engine']==native['engine'] and link['linked']['libq4t_server.a']==native['server']
    for name, value in link['inputs'].items():
        assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==value
    ingress = read('ingress.json.gz')
    assert ingress['binary']==live['ingress']
    assert ingress==read('ingress.json.gz',prior)
    assert len(ingress['objects'])==22
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for obj in ingress['objects'].values()
               for k,v in obj['inputs'].items())


def host():
    logs = read('reports.json.gz')['logs']
    inventory = json.loads(logs['--self-check'])
    assert inventory['inventory_current'] and inventory['mutation_checks']==41
    assert not inventory['errors'] and not logs['final----check-semantics.log']
    assert logs['default-rebuild.log'].count('\nbuilt ')==187
    assert 'ready '+read('native.json')['engine'] in logs['default-rebuild.log']
    unit = read('units-link.json')
    prior = json.loads(logs['first-units-link.json'])
    for k in ['engine','manifest','linked']:
        assert prior[k]==unit[k]
    path='tests/server_input_snapshot_test.cpp'
    assert prior['inputs']==dict(unit['inputs'],**{path:sha256(logs['before-erase.cpp'].encode()).hexdigest()})
    cases = logs['targets.txt'].splitlines()
    assert len(cases)==len(set(cases))==123
    def names(log, tag):
        return [r.split()[1] for r in logs[log].splitlines() if r.startswith('['+tag+'] ')]
    failures = names('fixed.log','FAIL')
    assert logs['fixed.log'].endswith('123 tests, 121 passed, 2 failed, 0 skipped\n')
    assert logs['fixed.log'].count('Invalid history condition')==2
    assert failures==logs['retry-list.txt'].splitlines()==names('retry.log','PASS')
    assert logs['retry.log'].endswith('2 tests, 2 passed, 0 failed, 0 skipped\n')
    assert sorted(names('fixed.log','PASS')+failures)==sorted(cases)
    assert {'vector_search_competing_read_budget_precedes_rewrite_and_embedding',
            'vector_read_memory_filters_scope_cancellation_and_file_content',
            'input_snapshot_admission_sees_verified_sizes_and_always_closes_pin'} <= set(cases)
    contrast = read('differential.json.gz')
    new = read('native.json')
    for label,key,source in [('prior','prior','baseline.cpp'),('current','engine','probe.cpp')]:
        link = contrast[label+'_link']
        assert link['engine']==new[key]
        assert link['linked']['libq4t_server.a']==new['prior_server' if label=='prior' else 'server']
        assert link['inputs']=={source:sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    before, after = [contrast[n].splitlines() for n in ('prior','current')]
    assert len(before)==len(after)==45
    results = {}
    for a,b in zip(before,after,strict=True):
        a,b = a.split(),b.split()
        assert len(a)==len(b)==12 and a[:3]==b[:3]
        count,cap,kind = int(b[0]),int(b[1]),b[2]
        assert count in (1,5,10) and cap in (0,2**64-1,513<<20)
        assert kind in ('auto','none','both','content','filtered')
        key = (count,cap,kind)
        assert key not in results
        assert a[3:9]==['200','ok','0','0','0','0'] and b[8]=='0'
        denied = (not cap and kind!='filtered') or (cap==513<<20 and kind=='auto')
        if denied:
            assert b[3:5]==['503','vector_read_memory_exhausted']
            assert int(b[6])>cap and b[7:]==['0','0','0','0','4']
        else:
            assert b[3:5]==['200','ok'] and a[9:11]==b[9:11] and int(b[11])>4
            if kind not in ('content','filtered'):
                assert int(b[7])>65536 and b[9:11]==['1','1']
            if kind=='filtered':
                assert b[5:10]==['0']*5
            else:
                assert 0<int(b[6])<=cap
        results[key]=int(b[7])
    assert results[10,513<<20,'both']>results[10,513<<20,'none']>results[1,513<<20,'none']


def earlier(live):
    early=read('early-check.json.gz')
    run=early['observed']
    assert early['lease']['status']=='COMMAND_FAILED' and run['engine']==live['engine']
    assert run['protected']==live['protected'] and run['protected_unchanged']
    assert run['model_exit']==0 and early['removed'] and run['ports_free']
    assert early['events'][-1]['event']=='lease_released'
    assert early['events'][-1]['monotonic']-early['events'][0]['monotonic']<300
    assert early['attempts']==0 and early['state']=='queued'
    assert len(early['requests']['requests'])==3
    state=early['requests']['observations'][-1]['ingestion']
    assert state['owned']==state['turns']==0
    assert json.loads(early['frames']['done.wire'])['status']=='in_progress'


def tls(live):
    business,wire=live['business'],read('wire.json.gz')
    assert business['model_pid']==live['pid'] and business['status']=='PASS'
    assert business['no_kernel_pressure'] and business['answers']=={'online':'42'}
    requests=business['requests']
    assert len(requests)==len({r['name'] for r in requests})==15
    denied={'content-refused','search-refused','rewrite-refused'}
    foreign={'foreign','foreign-content'}
    replies={}
    for r in requests:
        name=r['name']
        assert r['tenant']==('beta' if name in foreign|{'online'} else 'alpha')
        assert r['status']==(404 if name in foreign else 503 if name in denied else 200)
        replies[name]=json.loads(wire[name+'.wire'])
        if name in denied|foreign:
            body=replies[name]
            assert set(body)=={'error'}
            assert body['error']['code']==('object_not_found' if name in foreign else 'vector_read_memory_exhausted')
    assert json.loads(wire['rewrite-refused.request'])['rewrite_query'] is True
    for key in ['content','search']:
        assert wire[key+'.wire']==wire[key+'-recovered.wire']
    assert wire['search.request']==wire['search-refused.request']==wire['search-recovered.request']
    assert wire['filtered.wire']==wire['filtered-low.wire'] and not replies['filtered']['data']
    assert replies['done']['status']=='completed'
    source=HERE.parent/'serve-combined-delivery-20261217'
    text=(source/'registration/README.md').read_text()
    assert text in wire['upload.request'] and text==replies['content']['data'][0]['text']
    assert business['index_bytes']==replies['done']['usage_bytes']==len(text.encode())+7*1024*4
    rows=replies['search']['data']
    assert rows and not replies['search']['has_more']
    assert all(r['file_id']==replies['upload']['id'] and r['content'][0]['text'] in text for r in rows)
    assert any(live['manifest'][:12] in r['content'][0]['text'] for r in rows)
    choice=replies['online']['choices'][0]
    assert choice['message']['content'].strip()=='42' and choice['finish_reason']=='stop'
    obs={v['label']:v for v in business['observations']}
    first=obs['baseline']
    for name in ['drained','saved','limited','guarded','online','complete']:
        r=obs[name]
        assert r['events']==first['events'] and r['ready']==200 and not r['active'] and not r['body']
        assert r['objects']['workers_started']==1 and not r['objects']['controller_failures']
        assert r['optional']==first['optional'] and r['embedding']['state']=='ready'
        assert r['ingestion']['turns']>first['ingestion']['turns'] and not r['ingestion']['owned']
    for name in ['limited','guarded','online']:
        assert 0<obs[name]['headroom']<first['optional']
    for field in ['prompt','generated']:
        assert obs['saved'][field]==obs['guarded'][field]<obs['online'][field]
    assert obs['complete']['limit']==first['limit']
    assert obs['complete']['generated']==obs['online']['generated']
    assert obs['complete']['prompt']-obs['online']['prompt']==obs['saved']['prompt']-obs['drained']['prompt']>0


if __name__=='__main__':
    log=read('observation.json.gz')
    check_device(log)
    build(log['after'])
    host()
    earlier(log['after'])
    tls(log['after'])
    print('Verified 123 cases, 45 paired reads, early observation, 15 TLS requests and lease cleanup')
