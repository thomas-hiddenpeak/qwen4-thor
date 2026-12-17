"""Check bounded source selection against the actual stored row and TLS bytes."""
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-eval-pass-threshold-20261217'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] == new['retained']
    assert live['ingress'] == read('ingress.json.gz', HERE.parent/'serve-dense-json-admission-20261217')['binary']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    source = 'src/server/eval_stored_inputs.cpp'
    assert len(after) == 1156 and before.keys() == after.keys()
    assert {k for k in before if before[k] != after[k]} == {source}
    assert new['changed'] == {source:[before[source],after[source]]}
    assert sha256((ROOT/source).read_bytes()).hexdigest() == after[source]
    assert len(new['objects']) == 8 and 'CMakeFiles/q4t_server.dir/'+source+'.o' in new['objects']
    tests = read('unit.json.gz')
    logs = tests['logs']
    previous = read('unit.json.gz', PRIOR)['candidate-link']
    for mode,pins,log in [('baseline',old,'baseline-build.log'),('candidate',new,'unit-build.log')]:
        link = tests[mode+'-link']
        assert link['engine'] == pins['engine'] and link['source_manifest'] == pins['source_manifest']
        assert link['linked'] == previous['linked'] | {'libq4t_server.a':pins['server']}
        assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in link['sources'].items())
        assert mode+' '+link['binary'] in logs[log]
    assert tests['baseline-link']['sources'] == tests['candidate-link']['sources']
    assert len(tests['repro']) == 2 and set(tests['repro']) <= set(tests['tests'])
    assert len(set(tests['tests'])) == 18 and '18 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[FAIL] '+k in logs['baseline.log'] for k in tests['repro'])
    assert all('[PASS] '+k in logs['unit.log'] for k in tests['tests'])
    assert 'ready '+new['engine'] in logs['compile.log'] and 'warning:' not in logs['compile.log']
    inventory = json.loads(logs['self.log'])
    assert not inventory['errors'] and inventory['inventory_current'] and inventory['mutation_checks'] == 41
    for name,source in read('drivers.json.gz').items():
        compile(source,name,'exec')


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-storage-guard-release-20261216')['publication']
    record, lease = read('thor.json'), read('lease.json')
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
    assert len(queries)==lease['nvml_session']['completed_queries']==42
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released'] and record['cleanup']['after']['removed']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==4
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    for r in live['business']['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def selection(live, wire):
    def get(name, extension='.wire'):
        return json.loads(wire[name+extension],parse_float=Decimal)

    def source(name):
        return get(name,'.request')['data_source']['source']

    calls = live['business']['requests']
    assert len(calls)==len({r['name'] for r in calls})==20
    invalid = {'fraction':('limit','0.5'), 'rounded':('limit','1.00000000000000001'),
               'overflow':('created_after','9223372036854775808'),
               'negative':('created_before','-9223372036854775809')}
    for r in calls:
        key = r['name']
        assert r['status']==(400 if key in invalid else 404 if key=='foreign' else
                             201 if key in ('zero','near','exact','definition') else 200)
        assert r['tenant']==('beta' if key in ('foreign','independent') else 'alpha')
        assert len(wire.get(key+'.request','').encode())==r['bytes'] and key+'.wire' in wire
    for key,(field,number) in invalid.items():
        assert source(key)[field]==Decimal(number)
        assert get(key)['error']['param']=='data_source.source.'+field
    assert get('empty')['data']==[] and get('foreign')['error']['code']=='object_not_found'
    assert source('zero')['limit']==0
    saved, exact = get('record'), source('exact')
    assert saved['status']=='completed' and saved['store']
    assert saved['created_at']==exact['created_after']==exact['created_before']
    bound = source('near')['top_p']
    assert saved['top_p']==exact['top_p']>bound and float(bound)==float(exact['top_p'])
    assert {get(k)['id'] for k in ('zero','near','exact')}=={r['id'] for r in get('listed')['data']}
    for name in ('zero','near','exact'):
        run = get(name+'-poll0')
        assert run['status']=='completed' and run['id']==get(name)['id']
        assert run['data_source']['source']==source(name)
        items = get(name+'-page')['data']
        n = int(name=='exact')
        assert len(items)==n and run['result_counts']==dict(total=n,passed=n,failed=0,errored=0)
        if n:
            row, = items
            assert row['run_id']==run['id'] and row['datasource_item']['id']==saved['id']
            assert run['per_model_usage'][0]['invocation_count']==1
            assert row['datasource_item']['output_text'].strip()==row['sample']['output'][0]['content'].strip()=='42'
        else:
            assert run['per_model_usage'] is None
    for name in ('chat','independent'):
        assert get(name)['choices'][0]['message']['content'].strip()=='42'


if __name__=='__main__':
    obs = read('observation.json.gz')
    build(obs['after'])
    service(obs)
    selection(obs['after'], read('wire.json.gz'))
    print('Verified 18 native tests, 20 TLS requests, 4 rejected queries and one selected response')
