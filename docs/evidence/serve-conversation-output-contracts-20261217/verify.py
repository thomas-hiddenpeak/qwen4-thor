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


def build(live, unit):
    new, old = read('native.json'), read('native.json', BASE)
    assert new['prior'] == old['engine'] != new['engine'] == live['engine']
    assert new['prior_protocol'] == old['protocol'] != new['protocol'] == live['protocol']
    assert live['ingress'] == read('ingress.json.gz', BASE)['binary']
    assert new['prior_server'] == old['server'] != new['server']
    source = read('sources.json.gz')
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before = read('sources.json.gz', BASE)
    assert before.keys() == source.keys() and len(source) == new['sources'] == 1156
    changes = {k:[v, source[k]] for k,v in before.items() if v != source[k]}
    assert new['changed'] == changes == unit['after-build']['changed'] and len(changes)==5
    assert all(digest(ROOT/k)==v for k,(_,v) in changes.items())
    assert list(unit['before-build']['changed']) == ['src/server/responses_mcp_binding.cpp']
    assert len(new['objects']) == 16
    assert all('CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
               for k in changes if k.endswith('.cpp'))
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == old['retained'] | {main:old['objects'][main]}
    probe = read('recheck-build.json', HERE.parent/'serve-responses-generation-graph-20261217')
    for phase in ('before','after'):
        record = unit[phase+'-build']
        assert record['linked'] == probe['linked'] and len(record['linked'])==14
        assert record['source_manifest'] == old['source_manifest']
        for path, stamp in record['sources'].items():
            assert digest(ROOT/path) == stamp
        assert phase+' '+record[phase] in unit['logs'][phase+'-build.log']
    assert unit['before-build']['objects']['probe.cpp.o'] == unit['after-build']['objects']['probe.cpp.o']
    assert 'unit '+unit['after-build']['unit'] in unit['logs']['after-build.log']
    assert 'ready '+new['engine'] in unit['logs']['native.log']
    assert unit['tests'] == [l[7:] for l in unit['logs']['unit.log'].splitlines() if l.startswith('[PASS] ')]
    assert len(set(unit['tests']))==66 and '66 passed, 0 failed, 0 skipped' in unit['logs']['unit.log']
    inv = json.loads(unit['logs']['self.log'])
    assert inv['mutation_checks']==41 and inv['inventory_current'] and not inv['errors']
    total = 0
    for key, code in unit['suites']['exits'].items():
        log = unit['logs']['suite-'+key+'.log']
        assert code == 0 and log.strip().endswith('OK')
        total += int(re.search(r'Ran (\d+) tests',log)[1])
    assert total==86


def disk(unit):
    def row(name, status=200, code='', param='', **kw):
        return dict(name=name, status=status, code=code, param=param, **kw)
    missing = lambda k: row(k,404,'object_not_found')
    invalid = lambda k: row(k,400,'invalid_tool_output','input[1].output')
    prefix = [row('emit'),row('create'),row('initial',revision=1)]
    assert unit['before'] == prefix + [
        row('append'),row('receipt'),row('reopen',revision=2),row('item',revision=1),
        row('list',count=2),missing('other'),invalid('resume')]
    assert unit['after'] == prefix + [
        row('append',400,'invalid_tool_output','items[0].output'),
        row('receipt',409,'stored_write_outcome_unknown'),row('reopen',revision=1),
        missing('item'),row('list',count=1),missing('other'),row('retry'),row('replay'),
        row('after-replay',revision=2),row('after-list',count=2),row('resume')]
    assert unit['repair'] == [row('old-list',count=2),invalid('old-resume'),
        row('unrelated'),row('drop-unrelated'),row('remove'),row('replace'),row('corrected-resume')]
    for early in ('initial-repair','second-repair'):
        assert unit[early][2] == row('unrelated',400,'invalid_request','items[0].content')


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
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] == 59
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
    expected = [('allowlist-create',400),('allowlist-count',400),('create',200),('invoke',200),
                ('pending',200),('foreign',404),('bad',400),('missing-receipt',409),
                ('unchanged',200),('repair',200),('replay',200),('corrected',200),
                ('resume',200),('completed',200),('health',200)]
    assert [(r['name'],r['status']) for r in b['requests']]==expected
    rows={r['name']:r for r in b['requests']}
    assert {k for k,r in rows.items() if r['tenant']=='beta'}=={'foreign','health'}
    for k,code,param in [('allowlist-create','invalid_request','tool_choice'),
                         ('allowlist-count','invalid_request','tool_choice'),
                         ('foreign','object_not_found',None),('bad','invalid_tool_output','items[0].output'),
                         ('missing-receipt','stored_write_outcome_unknown',None)]:
        error=rows[k]['error']
        assert error['code']==code and error['param']==param
    assert rows['allowlist-count']['path']=='/v1/responses/input_tokens'
    assert rows['allowlist-create']['body']['tool_choice']['tools']==[]
    assert rows['invoke']['body']==dict(read('requests.json')['tool'],conversation=b['conversation'])
    assert b['events'][-1]=='response.completed' and b['events'].count('response.completed')==1
    assert b['events'].count('response.function_call_arguments.done')==1
    pages=b['pages']
    assert pages['pending']==pages['unchanged']==pages['corrected'][:-1]
    assert pages['corrected']==pages['completed'][:-2] and len(pages['completed'])==5
    call=b['call']
    assert pages['pending'][-1]==call and call['namespace']=='project' and call['name']=='read_project_record'
    doc=ROOT/'docs/MODEL.md'
    assert json.loads(call['arguments'])==dict(path='docs/MODEL.md',start_line=1,line_count=3)
    source=b['source']['source']
    assert b['source']['ok'] and source['sha256']==digest(doc)==read('requests.json')['sha256']
    lines=doc.read_text().splitlines()
    assert source['text']=='\n'.join(f'{i+1}: {line}' for i,line in enumerate(lines[:3]))
    assert source['citation']=='[docs/MODEL.md:L1-L3]'
    bad=rows['bad']['body']
    assert bad==rows['foreign']['body'] and bad['items'][0]['call_id']==call['call_id']
    assert json.loads(bad['items'][0]['output'])['ok'] is False
    assert rows['missing-receipt']['body']==dict(bad,q4t_replay_only=True)
    good=rows['repair']['body']
    assert rows['replay']['body']==dict(good,q4t_replay_only=True)
    answer=pages['corrected'][-1]
    assert good['items']==[dict(type='function_call_output',call_id=call['call_id'],output=answer['output'])]
    assert answer['call_id']==call['call_id'] and json.loads(answer['output'])==b['source']
    assert json.loads(pages['completed'][-1]['content'][0]['text'])==b['answers']['resume']
    assert b['answers']==dict(resume=dict(title=lines[0],citation=source['citation']),second_client='42')
    assert b['quality'] and rows['resume']['body']['conversation']==b['conversation']
    sdk=read('sdk.json.gz')
    assert set(sdk)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for label,data in sdk.items():
        assert data['version']==label
        assert set(data['cases'])=={'foreign','bad','missing-receipt','repair','replay'}
        for name,actual in data['cases'].items():
            request=rows[name]
            assert request['path']=='/v1/conversations/'+b['conversation']+'/items'
            fields={k:answer[k] for k in ('output','id','call_id')} if request['status']==200 else {
                k:request['error'][k] for k in ('code','param')}
            assert actual==dict(status=request['status'], body=request['body'], **fields)


if __name__=='__main__':
    unit=read('unit.json.gz')
    data=read('observation.json.gz')
    build(data['after'],unit)
    disk(unit)
    lease(data)
    business(data['after'])
    print('L2: 66 native, 86 Python, 15 TLS requests, 1 tool read, 30 offline SDK requests')
