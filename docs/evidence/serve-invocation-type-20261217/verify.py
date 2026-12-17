"""Offline verification of call contracts, store transitions, SDK and bounded TLS run."""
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

import sys
sys.path.insert(0,str(HERE))
from fixtures import fixtures, digest as request_id

PRIOR = HERE.parent/'serve-conversation-output-contracts-20261217'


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
    assert new['changed']==changed and list(changed)==['src/server/tool_result_contracts.cpp']
    assert all(digest(ROOT/k)==v for k,(_,v) in changed.items())
    assert len(new['objects'])==8 and new['retained']==old['retained']
    assert 'CMakeFiles/q4t_server.dir/src/server/tool_result_contracts.cpp.o' in new['objects']
    probe=read('observations.json.gz', HERE.parent/'serve-inline-discovery-20261217')['link']
    assert unit['old_probe']==probe['probe_sha256']
    assert unit['old_disk']==read('unit.json.gz', PRIOR)['after-build']['after']
    link=unit['link']
    assert link['engine']==new['engine'] and link['source_manifest']==new['source_manifest']
    assert link['linked']==probe['linked'] | {'libq4t_server.a':new['server']}
    assert all(digest(ROOT/k)==v for k,v in link['sources'].items())
    logs=unit['logs']
    for key in ('probe','disk','unit'):
        assert key+' '+link[key+'_sha256'] in logs['link.log']
    assert 'ready '+new['engine'] in logs['compile.log'] and 'warning:' not in logs['compile.log']
    assert unit['tests']==[l[7:] for l in logs['unit.log'].splitlines() if l.startswith('[PASS] ')]
    assert len(set(unit['tests']))==69 and '69 passed, 0 failed, 0 skipped' in logs['unit.log']
    inv=json.loads(logs['self.log'])
    assert inv['mutation_checks']==41 and inv['inventory_current'] and not inv['errors']
    assert unit['suites']['exits']=={'test_documents.py':0,'build_contract.py':0}
    assert 'Ran 12 tests' in logs['suites.log'] and 'generated contract drift' in logs['check-first.log']


def planned(unit):
    expected={route+'/'+k:(request_id(v),valid) for k,v,valid in fixtures() for route in ('create','count')}
    assert len(expected)==144 and len(set(d for d,_ in expected.values()))==72
    assert expected.keys()==unit['before'].keys()==unit['after'].keys()
    changes=set()
    for name,(identity,valid) in expected.items():
        previous,current=unit['before'][name],unit['after'][name]
        assert previous['body']==current['body']==identity
        assert current['accepted'] is valid and current['status']==(200 if valid else 400)
        if not valid:
            assert current['code']=='invalid_tool_output' and current['param'].endswith('.output')
        if previous!=current:
            assert valid and previous['status']==400 and previous['code']=='invalid_tool_output'
            changes.add(name)
    affected=['global-different']+[kind+'-'+suffix for kind in ('scoped','reserved','builtin')
                                   for suffix in ('after-switch','discovered','twice')]
    assert changes=={route+'/'+k for k in affected for route in ('create','count')}
    disk=unit['disk-check']
    assert disk['old']['status']==400 and disk['old']['value']['param']=='items[3].output'
    assert disk['new']['status']==200 and disk['new']['value']['id'].startswith('conv_')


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
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 57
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
    assert sum('released=1 outcome=success' in r for r in live['trace'])==3
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota=json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))
    b=live['business']
    assert b['model_pid']==live['pid'] and b['sdk']=='3.55.1' and b['reads']==1
    assert b['memory_events'][0]==b['memory_events'][1]
    expected=[('count-global-different',200),('count-scoped-after-switch',200),
              ('count-scoped-discovered',200),('invalid-count',400),('invalid-create',400),
              ('store-switched',200),('read-switched',200),('create',200),('invoke',200),
              ('foreign',404),('bad',400),('missing-receipt',409),('repair',200),
              ('replay',200),('resume',200),('health',200)]
    assert [(r['name'],r['status']) for r in b['requests']]==expected
    rows={r['name']:r for r in b['requests']}
    assert {k for k,r in rows.items() if r['tenant']=='beta'}=={'foreign','health'}
    for k,code,param in [('invalid-create','invalid_tool_output','input[2].output'),
                         ('invalid-count','invalid_tool_output','input[2].output'),
                         ('foreign','object_not_found',None),('bad','invalid_tool_output','items[0].output'),
                         ('missing-receipt','stored_write_outcome_unknown',None)]:
        error=rows[k]['error']
        assert error['code']==code and error['param']==param
    spec=read('requests.json')
    fixtures_by_name={k:v for k,v,_ in fixtures()}
    model=spec['tool']['model']
    assert set(b['counts'])=={'global-different','scoped-after-switch','scoped-discovered'}
    for k,tokens in b['counts'].items():
        entry=rows['count-'+k]
        assert entry['path']=='/v1/responses/input_tokens' and tokens>0
        assert entry['body']==dict(fixtures_by_name[k],model=model)
    for k in ('invalid-count','invalid-create'):
        assert rows[k]['body']==dict(fixtures_by_name['scoped-before-switch'],model=model)
    assert rows['store-switched']['body']==read('unit.json.gz')['disk-check']['req']['body']
    assert [v['type'] for v in b['history']]==['additional_tools']*2+['function_call','function_call_output']
    assert b['history'][-1]['output']=='ok' and b['history'][-1]['call_id']==b['history'][-2]['call_id']
    assert rows['invoke']['body']==dict(spec['tool'],conversation=b['conversation'])
    assert b['events'][-1]=='response.completed' and b['events'].count('response.completed')==1
    assert b['events'].count('response.function_call_arguments.done')==1
    call=b['call']
    assert call['namespace']=='project' and call['name']=='read_project_record'
    doc=ROOT/'docs/MODEL.md'
    assert json.loads(call['arguments'])==dict(path='docs/MODEL.md',start_line=1,line_count=3)
    source=b['source']['source']
    assert b['source']['ok'] and source['sha256']==digest(doc)==spec['sha256']
    lines=doc.read_text().splitlines()
    assert source['text']=='\n'.join(f'{i+1}: {line}' for i,line in enumerate(lines[:3]))
    assert source['citation']=='[docs/MODEL.md:L1-L3]'
    bad=rows['bad']['body']
    assert bad==rows['foreign']['body'] and bad['items'][0]['call_id']==call['call_id']
    assert json.loads(bad['items'][0]['output'])['ok'] is False
    assert rows['missing-receipt']['body']==dict(bad,q4t_replay_only=True)
    good=rows['repair']['body']
    assert rows['replay']['body']==dict(good,q4t_replay_only=True)
    assert b['receipt'] and good['items'][0]['call_id']==call['call_id']
    assert json.loads(good['items'][0]['output'])==b['source']
    assert b['answers']==dict(resume=dict(title=lines[0],citation=source['citation']),second_client='42')
    assert b['quality'] and rows['resume']['body']['conversation']==b['conversation']
    changed=rows['resume']['body']['tools'][0]
    assert changed['name']==call['namespace'] and changed['tools']==[dict(type='custom',name=call['name'])]
    health=rows['health']['body']
    assert health['input'][:-1]==fixtures_by_name['global-different']['input']
    assert health['tools']==fixtures_by_name['global-different']['tools']


if __name__=='__main__':
    unit=read('unit.json.gz')
    data=read('observation.json.gz')
    build(data['after'],unit)
    planned(unit)
    lease(data)
    business(data['after'])
    print('L2: 69 host tests, 144 planner comparisons, 1 model, 16 SDK requests, 3 generations, lease released')
