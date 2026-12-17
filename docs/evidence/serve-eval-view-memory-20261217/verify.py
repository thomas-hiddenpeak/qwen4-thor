"""Check public Evals views, source identity, actual low-headroom HTTP and cleanup."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-eval-stored-filters-20261217'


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
    sources = {'src/server/eval_runs.h','src/server/eval_runs.cpp','src/server/evals.cpp',
               'src/server/chat_http.cpp','include/q4t/server/evals.h'}
    assert len(after) == 1156 and before.keys() == after.keys()
    assert {k for k in before if before[k] != after[k]} == sources
    assert new['changed'] == {name:[before[name],after[name]] for name in sources}
    assert len(new['objects']) == 72
    assert 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    reflow = read('reflow.json')
    assert set(reflow) == {'src/server/eval_runs.cpp','src/server/evals.cpp'}
    for name in sources:
        data = (ROOT/name).read_bytes()
        if name in reflow:
            r = reflow[name]
            assert sha256(data).hexdigest() == r['current']
            lines = data.decode().splitlines()
            for index, (old_line, current_line) in r['changed'].items():
                assert lines[int(index)] == current_line
                lines[int(index)] = old_line
            original = ('\n'.join(lines)+'\n').encode()
            assert b''.join(original.split()) == b''.join(data.split())
            assert r['object'] == new['objects']['CMakeFiles/q4t_server.dir/'+name+'.o']
            assert r['original'] == after[name]
            data = original
        assert sha256(data).hexdigest() == after[name]
    unit = read('unit.json.gz')
    logs = unit['logs']
    linked = read('unit.json.gz', PRIOR)['candidate-link']['linked']
    for mode,pins,log in [('before',old,'prior-build.log'),('candidate',new,'unit-build.log')]:
        link = unit[mode+'-link']
        assert link['engine'] == pins['engine'] and link['source_manifest'] == pins['source_manifest']
        assert link['linked'] == linked | {'libq4t_server.a':pins['server']}
        assert 'probe '+link['probe_sha256'] in logs[log]
    assert unit['before-link']['probe_source'] == sha256((HERE/'probe.cpp').read_bytes()).hexdigest()
    link = unit['candidate-link']
    assert link['sources'][str((HERE/'probe.cpp').relative_to(ROOT))] == unit['before-link']['probe_source']
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in link['sources'].items())
    assert len(set(unit['tests'])) == 15 and '15 passed, 0 failed, 0 skipped' in logs['unit.log']
    assert all('[PASS] '+k in logs['unit.log'] for k in unit['tests'])
    assert 'AssertionError' in logs['compile.log']
    assert 'ready '+new['engine'] in logs['compile2.log']
    assert 'warning:' not in logs['compile2.log'] + logs['unit-build.log']
    inventory = json.loads(logs['self.log'])
    assert not inventory['errors'] and inventory['inventory_current'] and inventory['mutation_checks'] == 41
    for name,source in read('drivers.json.gz').items():
        compile(source,name,'exec')
    rows = lambda side: {(r['case'],r['high']):r for r in unit[side]}
    old_rows, now = rows('before'), rows('candidate')
    assert now.keys() == old_rows.keys() and len(now) == 30
    protected = {'defs','runs','run','report','outputs'}
    for key, row in now.items():
        name, high = key
        prior = old_rows[key]
        assert row['released'] and prior['released']
        assert prior['status'] == (404 if name=='foreign' else 200)
        assert not prior['checks']
        if name in protected:
            assert row['checks'] and row['last_observation'] > (512 << 20)
            if not high:
                assert row['status'] == 503 and row['code'] == 'eval_read_memory_exhausted'
                assert row['rows'] == 0 and not row['more']
                continue
        else:
            assert not row['checks']
        assert all(row[k] == prior[k] for k in ('status','code','rows','more'))
    assert [now[name,True]['rows'] for name in ('defs','runs','outputs')] == [9,9,8]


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
    assert len(queries)==lease['nvml_session']['completed_queries']==38
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released'] and record['cleanup']['after']['removed']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==1
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    for r in live['business']['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def business(live):
    wire = read('wire.json.gz')
    def get(name, ext='.wire'):
        return json.loads(wire[name+ext])
    data = live['business']
    assert data['status']=='PASS' and data['model_pid']==live['pid']
    assert data['no_kernel_pressure'] and data['answers']=={'online':'42'}
    calls = data['requests']
    assert len(calls)==len({r['name'] for r in calls})==16
    assert {k for k in wire if k.endswith('.request')}=={'create.request','start.request','online.request'}
    for r in calls:
        name = r['name']
        assert r['tenant']==('beta' if name in ('foreign','online') else 'alpha')
        assert r['bytes']==len(wire.get(name+'.request','').encode())
        assert r['method']==('POST' if r['bytes'] else 'GET')
        if name in ('list','detail','report','outputs'):
            assert r['status']==503 and set(get(name))=={'error'}
            assert get(name)['error']['code']=='eval_read_memory_exhausted'
        elif name=='foreign':
            assert r['status']==404 and get(name)['error']['code']=='object_not_found'
        else:
            assert r['status']==(201 if name in ('create','start') else 200)
    detail = get('poll0')
    assert detail['id']==get('start')['id'] and detail['eval_id']==get('create')['id']
    assert detail['status']=='completed'
    assert detail['result_counts']==dict(total=8,passed=4,failed=4,errored=0)
    assert get('recovered-detail')==detail and get('recovered-list')['data']==[detail]
    assert detail['id'] in wire['recovered-report.wire'] and 'Count' in wire['recovered-report.wire']
    rows = get('original')['data']
    assert [r['datasource_item_id'] for r in rows]==list(range(8))
    assert [r['status'] for r in rows]==['pass','fail']*4
    assert len({r['id'] for r in rows})==8 and all(r['run_id']==detail['id'] for r in rows)
    assert get('recovered')==get('original') and not get('original')['has_more']
    assert get('first')['data']==rows[:1] and get('last-failed')['data']==rows[-1:]
    assert all(get(name)['has_more'] for name in ('first','last-failed'))
    answer = get('online')['choices'][0]
    assert answer['message']['content'].strip()=='42' and answer['finish_reason']=='stop'
    first,saved,low,guarded,online,last = data['observations']
    assert first['limit']==saved['limit']==last['limit']==(20480<<20)
    assert low['limit']==guarded['limit']==online['limit']<first['limit']
    assert saved['generated']==guarded['generated']==0<online['generated']==last['generated']
    for row in data['observations']:
        assert row['optional']==first['optional'] and row['events']==first['events']
        assert not any(row['objects'][key] for key in ('workers_reaped','controller_failures','controller_recoveries'))
    for row in (low,guarded,online):
        assert (550<<20)<row['headroom']<row['optional']


if __name__=='__main__':
    evidence = read('observation.json.gz')
    build(evidence['after'])
    service(evidence)
    business(evidence['after'])
    print('Evals views: 30 comparisons, 15 native tests, one Thor lease, 16 TLS requests, clean shutdown')
