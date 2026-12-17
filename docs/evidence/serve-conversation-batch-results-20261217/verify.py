"""Check route, request, prior state and field-level evidence without a live store."""
from collections import Counter
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from programs import cases
from corpus import identity, inputs, invocation, discovery, direct, bodies, project
sys.path.insert(0, str(here))
from history import samples as histories
from imports import samples as imports

def read(p):
    return json.load(gzip.open(p/'observations.json.gz'))


def compare(expected, got, request):
    assert expected['request'] == got['request'] == identity(request)
    ok = expected['accepted']
    assert got['accepted'] is ok
    assert expected['status'] == (200 if ok else 400)
    if ok:
        assert not expected['code'] and not expected['param'] and not got['path']
    else:
        field, index, suffix = got['path']
        assert expected['param'] == f'{field}[{index}].{suffix}'
        assert expected['code'] == ('invalid_tool_output' if suffix=='output' else 'invalid_request')


def verify():
    data = read(here)
    assert data['disk'] == json.load(gzip.open(invocation/'unit.json.gz'))['link']['disk_sha256']
    current = data['complete']
    rows = inputs()
    assert len(rows)==180
    routes=('conversation_create','conversation_items_create')
    keys={route+'/'+k for k in rows for route in routes}
    assert data['native'].keys()==data['before'].keys()==current['snapshot'].keys()==current['bare'].keys()==keys
    for k,r in data['native'].items():
        body=rows[k.split('/',1)[1]]
        assert data['before'][k] == dict(request=identity(body),accepted=True,path=[])
        compare(r,current['snapshot'][k],body)
    assert Counter(r['code'] for r in data['native'].values())=={'':162,'invalid_tool_output':172,'invalid_request':26}
    assert {k for k in keys if current['bare'][k]!=current['snapshot'][k]}=={
        routes[1]+'/'+s for s in ('missing-id','missing-id-filtered','unfinished-call','inferred-foreign-name','duplicate-implicit')}
    changes=[k for k in keys if data['final']['snapshot'][k]!=current['snapshot'][k]]
    assert len(changes)==6 and all(data['final']['snapshot'][k]['path'][0]=='namespace' for k in changes)
    log=data['logs']
    assert 'cannot import name' in log['initial-import.log']
    assert 'expected unique stored tool calls' in log['trial.log']
    assert '[] !=' in log['suite-test_generation_schema.py.log'] and "'namespace', 2" in log['final-contract.log']
    outcomes=Counter()
    assert len(data['history'])==len(data['complete-snapshot'])==48
    for k, seed, body in histories():
        native=data['history'][k]
        selected=data['complete-snapshot'][k]
        assert native['prior']==identity(seed) and selected['history']==identity(native['history'])
        assert len(native['history'])==len(seed['items'])
        compare(native,selected,body)
        outcomes[native['accepted'],selected['static']]+=1
    assert outcomes=={(True,True):18,(False,True):18,(False,False):12}
    assert len(data['imports'])==len(current['bound'])==len(current['unbound'])==54
    rejected=set()
    for k, seed, body in imports():
        native=data['imports'][k]
        assert native['prior']==identity(seed)
        compare(native,current['bound'][k],body)
        assert current['unbound'][k]==dict(request=identity(body),accepted=True,path=[])
        if native['accepted'] and not data['imports-trial'][k]['accepted']:
            rejected.add(k)
    assert rejected=={'responses/'+s for s in ('int/full/integer','none/full/integer','none/full/free')}
    assert sum(v['accepted'] for v in current['bound'].values())==30
    assert len(data['program-native'])==20 and len(data['program-resume'])==7
    mismatches=[]
    for k,body in cases():
        for route in routes:
            label=route+'/'+k
            native=data['program-native'][label]
            compare(native,data['program-snapshot'][k],body)
            if native['accepted']!=data['program-complete'][label]['accepted']:
                mismatches.append(label)
            if native['accepted']:
                r=data['program-resume'][k]
                assert r['request']==identity(body) and r['status']==400 and r['code']=='invalid_program_state'
    assert mismatches==['conversation_items_create/implicit-parent']
    assert sum(r['accepted'] for r in data['program-native'].values())==14
    # Compare the raw body digest with the original probe's mode-specific digest.
    original=read(direct)
    for group, table, raw in [('original',bodies(),'native'),('project',project(),'project-native')]:
        assert original[raw].keys()==current[group].keys()
        for k,r in original[raw].items():
            mode,op,name=k.split('/',2)
            body=table[name]
            assert r['request']==identity(dict(body=body,beta=mode=='agent',count=op=='count'))
            compare(dict(r,request=identity(body)),current[group][k],body)
    past=data['regression']
    assert past['direct']==read(here.parent/'serve-inline-tool-pairing-20261217')['decisions']
    assert len(past['direct'])==1284 and len(past['archival'])==18
    source=read(discovery)
    for k,pair in past['archival'].items():
        assert pair==[table['conversation/'+k]['accepted'] for table in
                      (source['edges-native'],source['alternate']['append'])]
    for name,n in [('complete-contract.log',32),('app.log',35),('suite-test_documents.py.log',12),
                   ('suite-test_candidate_inputs.py.log',10),('suite-test_chat_audio.py.log',9),
                   ('suite-test_file_inputs.py.log',4),('suite-test_history_association.py.log',22),
                   ('suite-test_stored_history.py.log',14)]:
        assert f'Ran {n} tests' in log[name] and log[name].strip().endswith('OK')
    assert {k for k,v in data['suites']['exits'].items() if v}=={'test_generation_schema.py'}
    print('PASS 482 contextual comparisons, 7 denied program resumes, 1900 prior decisions, 138 tests')


if __name__=='__main__':
    verify()
