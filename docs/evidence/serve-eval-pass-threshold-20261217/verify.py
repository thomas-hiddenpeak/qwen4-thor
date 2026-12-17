"""Verify the actual Evals grading, recovery, reader and lease records offline."""
from decimal import Decimal
import runpy
from hashlib import sha256
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-dense-json-admission-20261217'
ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'


def read(name, directory=HERE):
    raw = (directory/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()

PRIOR = HERE.parent/'serve-dense-object-reply-20261217'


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
    assert changed==new['changed'] and len(changed)==6
    assert all(digest(ROOT/k)==v for k,(_,v) in changed.items())
    assert len(new['objects'])==15 and new['retained']==old['retained']
    for k in changed:
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    prev=read('unit.json.gz', PRIOR)['link']
    logs=unit['logs']
    for role,pins,build_log in [('baseline',old,'baseline-build'),('candidate',new,'unit-build')]:
        link=unit[role+'-link']
        assert link['source_manifest']==pins['source_manifest'] and link['engine']==pins['engine']
        assert link['linked']==prev['linked'] | {'libq4t_server.a':pins['server']}
        assert role+' '+link['binary'] in logs[build_log+'.log']
        for k,v in link['sources'].items():
            if k=='tests/server_evals_test.cpp' and role=='baseline':
                assert sha256(unit['repro_source'].encode()).hexdigest()==v
            else:
                assert digest(ROOT/k)==v
    assert 'ready '+new['engine'] in logs['compile.log'] and 'warning:' not in logs['compile.log']
    assert len(set(unit['repro']))==4
    assert unit['repro']==[l[7:] for l in logs['baseline.log'].splitlines() if l.startswith('[FAIL] ')]
    assert set(unit['repro']) <= set(unit['tests'])
    assert unit['tests']==[l[7:] for l in logs['unit.log'].splitlines() if l.startswith('[PASS] ')]
    assert len(set(unit['tests']))==22 and '22 passed, 0 failed, 0 skipped' in logs['unit.log']
    inv=json.loads(logs['self.log'])
    assert inv['mutation_checks']==41 and inv['inventory_current'] and not inv['errors']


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
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 46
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
    assert sum('released=1 outcome=success' in r for r in live['trace'])==4
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota=json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    b=live['business']
    assert b['model_pid']==live['pid'] and b['status']=='PASS'
    assert b['answers']=={'online':'42'} and len(b['requests'])==20
    wire=read('wire.json.gz')
    for r in b['requests']:
        name=r['name']
        assert name+'.wire' in wire
        assert r['tenant']==('beta' if name in ('crossrun','crossitem','online') else 'alpha')
        assert r['status']==(404 if name.startswith('cross') else 201 if name.endswith(('-create','-run')) else 200)
        assert len(wire.get(name+'.request','').encode())==r['bytes']
        assert r['method']==('POST' if r['bytes'] else 'GET')
    def decode(name):
        return json.loads(wire[name],parse_float=Decimal)
    def reply(name):
        return decode(name+'.wire')
    for prefix,polls,verdict,invocations in [('control',4,True,1),('test',3,False,2)]:
        definition=reply(prefix+'-create')
        criteria=decode(prefix+'-create.request')['testing_criteria']
        assert definition['testing_criteria']==criteria
        done=reply(prefix+'-poll'+str(polls-1))
        assert done['id']==reply(prefix+'-run')['id'] and done['status']=='completed'
        assert done['result_counts']==dict(total=1,passed=int(verdict),failed=int(not verdict),errored=0)
        usage,=done['per_model_usage']
        assert usage['model_name']=='qwen3-embedding-0.6b'
        assert usage['invocation_count']==invocations and usage['total_tokens']==usage['prompt_tokens']>0
        assert sum('id='+done['id']+' ' in s for s in live['trace'])==invocations
        item,=reply(prefix+'-page')['data']
        assert item['eval_id']==definition['id'] and item['run_id']==done['id']
        assert item['status']==('pass' if verdict else 'fail')
        for c,g,count in zip(criteria,item['results'],done['per_testing_criteria_results'],strict=True):
            ok=g['score']>=c['pass_threshold']
            assert g['passed'] is ok and g['name']==c['name']==count['testing_criteria']
            assert count['passed']==int(ok) and count['failed']==int(not ok)
            if prefix=='test':
                assert ok==g['name'].endswith('-equal')
                assert g['name']+'</th><td>'+str(int(ok))+'</td><td>'+str(int(not ok))+'</td>' in wire['report.wire']
    assert len(criteria)==8 and item['results'][0]['score']==reply('control-page')['data'][0]['results'][0]['score']
    for i in range(4):
        a,c=criteria[i]['pass_threshold'],criteria[i+4]['pass_threshold']
        assert item['results'][i]['score']==item['results'][i+4]['score']==a
        assert a<c and float(a)==float(c)
    assert criteria[4]['pass_threshold']-criteria[0]['pass_threshold']==Decimal('1e-22')
    assert reply('detail')==item and reply('fail')['data']==[item] and reply('pass')['data']==[]
    assert all(reply(k)['error']['code']=='object_not_found' for k in ('crossitem','crossrun'))
    answer=reply('online')['choices'][0]
    assert answer['message']['content'].strip()=='42' and answer['finish_reason']=='stop'
    for r in b['observations']:
        assert r['ready']==200 and not any(r['events'].values()) and not r['body'] and not r['active']
        assert r['objects']['state']=='ready' and r['objects']['workers_started']==1
        assert not r['jobs']['owned'] and not r['jobs']['input_reserved_bytes']


def clients():
    results=read('readers.json.gz')
    before,after=results['before-sdk'],results['after-sdk']
    assert after==results['archive-sdk']
    expected={label:valid for label,_,valid,_ in runpy.run_path(str(HERE/'readers.py'))['variants']()}
    assert len(expected)==38 and sum(expected.values())==18
    package=results['standalone']
    assert len(package['files'])==5 and all(digest(ROOT/k)==v for k,v in package['files'].items())
    assert all(package['files']['tools/serve_responses/'+k]==v for k,v in after['clients'].items())
    assert before['clients']!=after['clients'] and before['expected']==after['expected']==expected
    sdks={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert before['results'].keys()==after['results'].keys()==sdks
    for sdk in sdks:
        old,now=before['results'][sdk],after['results'][sdk]
        assert now['version']==old['version']==sdk.split('-')[1]
        assert now['requests']==old['requests']==len(expected)
        assert old['accepted']==dict.fromkeys(expected,True) and now['accepted']==expected
    assert len(results['reader-suites'])==8
    for k,row in results['reader-suites'].items():
        assert row['exit']==0
        if k.startswith('python'):
            assert 'Ran 8 tests' in row['output'] and row['output'].strip().endswith('OK')
        elif 'required_fields' in k:
            assert json.loads(row['output'])['distinct_bodies']==99
        else:
            assert json.loads(row['output'])['repeated_cursor']


if __name__=='__main__':
    data=read('observation.json.gz')
    build(data['after'],read('unit.json.gz'))
    lease(data)
    business(data['after'])
    clients()
    print('Evals verified: 22 native tests, 20 TLS requests, 6 SDKs and 228 reader verdicts')
