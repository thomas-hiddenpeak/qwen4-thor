"""Offline verification of dense object reads, writes and bounded TLS run."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-dense-json-admission-20261217'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'


def read(name, directory=HERE):
    raw = (directory/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()

PRIOR = HERE.parent/'serve-invocation-type-20261217'


def build(live, unit):
    new, old = read('native.json'), read('native.json', PRIOR)
    assert new['prior'] == old['engine'] != new['engine'] == live['engine']
    assert new['prior_protocol'] == old['protocol'] != new['protocol'] == live['protocol']
    assert live['ingress'] == read('ingress.json.gz', BASE)['binary']
    assert new['prior_server'] == old['server'] != new['server']
    source = read('sources.json.gz')
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before = read('sources.json.gz', PRIOR)
    assert before.keys() == source.keys() and len(source) == new['sources'] == 1156
    changed = {k:[v,source[k]] for k,v in before.items() if v != source[k]}
    assert new['changed']==changed and list(changed)==['src/server/object_store.cpp']
    assert all(digest(ROOT/k)==v for k,(_,v) in changed.items())
    assert len(new['objects'])==8 and new['retained']==old['retained']
    assert 'CMakeFiles/q4t_server.dir/src/server/object_store.cpp.o' in new['objects']
    probe=read('unit.json.gz', PRIOR)['link']
    baseline=unit['before-link']
    assert baseline['engine']==old['engine'] and baseline['linked']==probe['linked']
    assert baseline['source_manifest']==old['source_manifest']
    assert baseline['probe_source']==digest(HERE/'probe.cpp')
    assert 'probe '+baseline['probe_sha256'] in unit['logs']['before-build.log']
    link=unit['link']
    assert link['engine']==new['engine'] and link['source_manifest']==new['source_manifest']
    assert link['linked']==probe['linked'] | {'libq4t_server.a':new['server']}
    assert all(digest(ROOT/k)==v for k,v in link['sources'].items())
    logs=unit['logs']
    for key in ('probe','unit'):
        assert key+' '+link[key+'_sha256'] in logs['link.log']
    assert 'ready '+new['engine'] in logs['compile.log'] and 'warning:' not in logs['compile.log']
    assert unit['tests']==[l[7:] for l in logs['unit.log'].splitlines() if l.startswith('[PASS] ')]
    assert len(set(unit['tests']))==100 and '100 passed, 0 failed, 0 skipped' in logs['unit.log']
    inv=json.loads(logs['self.log'])
    assert inv['mutation_checks']==41 and inv['inventory_current'] and not inv['errors']
    assert unit['suites']['exits']=={'test_documents.py':0,'build_contract.py':0}
    assert 'Ran 12 tests' in logs['suites.log']


def lease(data):
    row, thor = read('lease.json'), read('thor.json')
    nvml = row['nvml_session']
    events, queries, live = (data[k] for k in ('events', 'queries', 'after'))
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['lease_inherited_by_child'] and row['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == thor['seconds'] < 300
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 37
    assert {q['status'] for q in queries} == {'OK'}
    assert {tuple(q['pids']) for q in queries} == {(), (live['pid'],)}
    assert live['starts'] == 1 and thor['revision'] == live['registered_revision'] == 792
    assert thor['registered_state'] == 'STOPPED'
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    cleanup = thor['cleanup']['after']
    assert thor['lease_released'] and cleanup['removed'] and cleanup['child'] == 0
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']


def business(live):
    pub = read('issued.json',ISSUED)['publication']
    assert live['registered_engine']==pub['engine']!=live['engine'] and pub['desired']=='STOPPED'
    assert live['manifest']==pub['primary'] and len(live['protected'])==pub['protected_files']
    assert sum('released=1 outcome=success' in r for r in live['trace'])==1
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota=json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    b=live['business']
    assert b['model_pid']==live['pid'] and b['status']=='PASS'
    assert b['answers']=={'online':'42'} and b['no_kernel_pressure']
    wire=read('wire.json.gz')
    names='create original metadata list append foreign small read online recovered retry final'.split()
    expected=[200,200,503,503,503,404,200,200,200,200,200,200]
    assert [(r['name'],r['status']) for r in b['requests']]==list(zip(names,expected))
    data={n:json.loads(wire[n+'.wire']) for n in names}
    root='/v1/conversations'
    path=root+'/'+data['create']['id']
    other=root+'/'+data['small']['id']
    assert path!=other
    for r in b['requests']:
        k=r['name']
        assert r['tenant']==('beta' if k in ('foreign','small','read','online') else 'alpha')
        assert r['path']==dict(create=root,metadata=path,small=root,read=other+'/items',
                               online='/v1/chat/completions').get(k,path+'/items')
        body=wire.get(k+'.request','')
        assert r['bytes']==len(body.encode())<65536 and r['method']==('POST' if body else 'GET')
        if r['status']!=200:
            assert set(data[k])=={'error'}
            assert data[k]['error']['code']==('object_not_found' if k=='foreign' else 'object_reply_memory_exhausted')
    assert wire['original.wire']==wire['recovered.wire']
    source=json.loads(wire['create.request'])['items'][0]['content']
    assert source==[{'type':'input_text','text':'evidence'}]*600
    original=data['original']['data']
    assert len(original)==1 and original[0]['content']==source
    assert wire['append.request']==wire['retry.request']==wire['small.request']
    assert 'q4t note' in wire['read.wire'] and 'q4t note' in wire['retry.wire']
    final=data['final']
    assert len(final['data'])==2 and not final['has_more'] and len(data['retry']['data'])==1
    assert all(final['data'].count(row)==1 for row in original+data['retry']['data'])
    choice=data['online']['choices'][0]
    assert choice['finish_reason']=='stop' and choice['message']['content'].strip()=='42'
    rows=b['observations']
    assert [r['label'] for r in rows]==['baseline','saved','limited','guarded','online','complete']
    for i,r in enumerate(rows):
        assert r['ready']==200 and r['events']==rows[0]['events'] and not any(r['events'].values())
        assert r['optional']==rows[0]['optional'] and r['body']==0 and not r['active']
        if 2<=i<=4:
            assert r['limit']<rows[0]['limit'] and 0<r['headroom']<r['optional']
        else:
            assert r['limit']==rows[0]['limit']
        if i:
            h=r['objects']
            assert h['workers_started']==1 and h['state']=='ready'
            assert h['workers_reaped']==h['controller_failures']==h['controller_recoveries']==0
    assert rows[0]['generated']==rows[3]['generated']<rows[4]['generated']==rows[5]['generated']


def pressure(unit):
    old,new=({v['case']:v for v in unit[k]} for k in ('before','after'))
    assert len(old)==len(unit['before'])==len(unit['after'])==18 and old.keys()==new.keys()
    reads={'get','get_copy','list','metadata','items'}
    writes={'put','put_copy','batch','update','large'}
    for name,v in new.items():
        earlier=old[name]
        for r in (earlier,v):
            assert not r['remaining'] and not r['unknown'] and r['workers']==1
        assert earlier['http']==(404 if name=='foreign' else 503 if name in ('items','large') else 200)
        if name in reads|writes:
            assert v['http']==503 and v['code']==('object_reply_memory_exhausted' if name in reads
                                                   else 'object_write_memory_exhausted')
            assert v['calls']==(2 if name.endswith('_copy') else 1)
            if name not in ('large','items'):
                assert earlier['calls']==0 and earlier['bytes']<65536 and v['requested']>2**20
        else:
            assert (earlier['http'],earlier['code'])==(v['http'],v['code'])
    for key in ('get_copy','put_copy'):
        assert new[key]['requested']>14*2**20>new[key[:-5]]['requested']
    for key in ('tiny','put_plain','get_plain','foreign'):
        assert not new[key]['calls']
    assert all(new[k]['calls']==2 for k in ('get_ok','put_ok','batch_ok'))
    assert new['items_ok']['calls']==3 and old['items']['code']=='conversation_read_memory_exhausted'


if __name__=='__main__':
    assert __debug__
    data=read('observation.json.gz')
    unit=read('unit.json.gz')
    build(data['after'],unit)
    pressure(unit)
    lease(data)
    business(data['after'])
    print('PASS 18 object cases, 100 native tests, 41 inventory checks, 1 model, 12 TLS requests')
