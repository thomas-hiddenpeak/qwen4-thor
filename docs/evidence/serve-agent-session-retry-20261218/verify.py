"""Verify the session retry, pending tool calls and TLS cleanup without a model."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-conversation-delete-retry-20261218'


def read(key, folder=HERE):
    data = (folder/key).read_bytes()
    return json.loads(gzip.decompress(data) if key.endswith('.gz') else data)


def service(data):
    live, events, queries = data['after'], data['events'], data['queries']
    pub = read('issued.json', HERE.parent/'serve-combined-delivery-20261217')['publication']
    record, lease = read('thor.json'), read('lease.json')
    assert record['arch']=='aarch64' and 'Thor' in record['model']
    assert record['registered_state']==pub['desired']=='STOPPED' and record['revision']==794
    assert live['manifest']==pub['primary'] and live['registered_engine']==pub['engine']
    assert live['protected_unchanged'] and len(live['protected'])==pub['protected_files']==13
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['compute_backend']=='nvml' and lease['nvml_session']['status']=='OK'
    assert lease['nvml_session']['worker_reaped']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['monotonic']-events[0]['monotonic']==record['seconds']<300
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert len(queries)==lease['nvml_session']['completed_queries']==43
    assert all(q['status']=='OK' and q['pids'] in ([], [live['pid']]) for q in queries)
    assert record['lease_released']
    assert record['credentials_removed'] and record['policy_removed'] and not record['active_processes_remaining']
    assert live['status']=='PASS' and live['model_exit']==0 and live['ports_free'] and live['starts']==1
    assert sum('released=1 outcome=success' in line for line in live['trace'])==2
    assert live['trace'][-2].endswith('shutdown complete (0 in-flight remaining)')
    quota = json.loads(live['trace'][-1].split('] ',1)[1])
    assert quota['event']=='server_destroyed' and quota['enabled']
    assert all(quota[k]==0 for k in ('live_bytes','pending_bytes','unknown_bytes','charged_bytes'))


def build(live):
    old, new = read('native.json', PRIOR), read('native.json')
    assert old['engine'] == new['prior'] != new['engine'] == live['engine']
    assert old['protocol'] == new['prior_protocol'] != new['protocol'] == live['protocol']
    assert old['server'] == new['prior_server'] != new['server']
    assert old['retained'] | {'libq4t_server.a':old['server']} == new['retained']
    assert sha256(gzip.decompress((HERE/'sources.json.gz').read_bytes())).hexdigest() == new['source_manifest']
    before, after = read('sources.json.gz', PRIOR), read('sources.json.gz')
    changed = {'src/server/'+s+'.cpp' for s in ('chat_capabilities', 'chat_http', 'agent_session_cancel', 'agent_session_http',
                                 'agent_session_turn', 'responses_item_shape')}
    changed.add('include/q4t/server/agent_session.h')
    assert len(after)==1157 and before.keys()==after.keys()
    assert {k for k in before if before[k]!=after[k]}==changed
    assert new['changed']=={k:[before[k],after[k]] for k in changed}
    assert len(new['objects'])==34 and 'CMakeFiles/q4t.dir/src/main.cpp.o' in new['objects']
    for name in changed:
        assert sha256((ROOT/name).read_bytes()).hexdigest()==after[name]
        if name.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+name+'.o' in new['objects']
    ingress = read('ingress.json.gz')
    assert live['ingress']==ingress['binary']!=ingress['prior']
    assert len(ingress['objects'])==22
    files={k:v for r in ingress['objects'].values() for k,v in r['inputs'].items()}
    assert len(files)==91 and 'src/service/ingress_transport.cpp' in files
    assert all(sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in files.items())
    earlier = read('ingress.json.gz', PRIOR)
    assert {k for k,v in ingress['objects'].items() if earlier['objects'][k] != v} == {
        'CMakeFiles/q4t_ingress.dir/src/service/ingress_main.cpp.o'}
    u = read('unit.json.gz')
    logs = u['logs']
    assert all('warning:' not in s for s in logs.values())
    assert logs['compile-fixed.log'].rstrip().endswith('ready '+new['engine'])
    assert 'all input checks passed' in logs['preflight.log']
    assert logs['ingress.log'].rstrip().endswith('ingress 22 '+ingress['binary'])
    assert logs['baseline-compile.log'].rstrip().endswith('ready '+u['baseline']['engine'])
    assert u['baseline']['changed']=={'src/server/responses_item_shape.cpp':
                                      new['changed']['src/server/responses_item_shape.cpp']}
    assert u['baseline-link']['linked']['libq4t_server.a']==u['baseline']['server']
    assert u['candidate-link']['engine'] in logs['compile.log']
    original = (HERE/'probe.cpp').read_text()
    assert u['baseline_probe']==original.replace('Probe("") && Probe("unseen")','Probe("unseen")')
    for mode, program, log in [('baseline',u['baseline_probe'],'link-baseline-separated'),
                               ('candidate',original,'link-candidate')]:
        link=u[mode+'-link']
        assert link['inputs']=={'probe.cpp':sha256(program.encode()).hexdigest()}
        assert logs[log+'.log'].strip()==mode+' '+link['binary']
    assert logs['same-key-before.log'].splitlines()==[
        'no-key tool 200 ok waiting 1','no-key cancel 200 ok cancelled 0',
        'new-key tool 200 ok waiting 1','new-key cancel 409 idempotency_key_conflict waiting 1']
    assert logs['separate.log'].splitlines()==[
        'new-key tool 200 ok waiting 1','new-key cancel 200 ok cancelled 0']
    assert logs['after.log'].splitlines()==[
        f'{key} {action} 409 stored_write_outcome_unknown waiting 2'
        for key in ('no-key','new-key') for action in ('tool','cancel')]
    assert u['initial_build_error'] and 'fixture passed' in logs['fixture.log']
    assert 'generated contract drift' in u['initial_semantics_error']
    oldunit=u['native-initial']
    assert {k for k in changed if oldunit['changed'][k]!=new['changed'][k]}=={
        'src/server/chat_capabilities.cpp'}
    assert u['units-initial-link']['inputs']==u['units-link']['inputs']
    for stage,source,log in [('units-initial-link',oldunit,'link-units-fixed'),
                              ('units-link',new,'link-units-final')]:
        tests=u[stage]
        assert tests['engine']==source['engine'] and tests['manifest']==source['source_manifest']
        assert tests['linked']['libq4t_server.a']==source['server']
        assert logs[log+'.log'].strip()=='units '+tests['binary']
        for name,digest in tests['inputs'].items():
            assert sha256(((ROOT if '/' in name else HERE)/name).read_bytes()).hexdigest()==digest
    failed='chat_capabilities_native_responses_state_and_recovery'
    assert '19 tests, 18 passed, 1 failed, 0 skipped' in logs['unit.log']
    assert '[FAIL] '+failed in logs['unit.log']
    assert logs['caps-final.log'].splitlines()==['[PASS] '+failed,'1 tests, 1 passed, 0 failed, 0 skipped']
    passed={s[7:] for s in logs['unit.log'].splitlines() if s.startswith('[PASS] ')}
    assert passed | {failed} == set(u['tests']) and len(passed)==18
    assert 'FAILED (failures=3)' in logs['native-first.log']
    assert all(logs[k+'.log'].rstrip().endswith('OK') for k in ('native-updated','optional'))


def failure(success):
    first = read('first.json.gz')
    lease, events, queries = first['lease'], first['events'], first['queries']
    after, sdk = first['after'], first['sdk']
    assert after['ingress']==read('ingress.json.gz',PRIOR)['binary']!=success['ingress']
    assert after['engine']==success['engine'] and after['protected']==success['protected']
    assert after['ports_free'] and after['protected_unchanged'] and after['model_exit']==0
    assert after['status']=='INCOMPLETE' and after['starts']==1
    assert len(after['trace'])==2 and 'shutdown complete' in after['trace'][0]
    assert lease['status']=='COMMAND_FAILED' and lease['child_returncode']==1
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['status']=='OK'
    assert len(queries)==lease['nvml_session']['completed_queries']==44
    assert all(q['status']=='OK' and q['pids'] in ([], [after['pid']]) for q in queries)
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert not any(e.get('conflicts') or e.get('unreadable_processes') for e in events)
    assert round(events[-1]['monotonic']-events[0]['monotonic'],2)==48.51
    assert first['credentials_removed'] and first['process_gone']
    assert sdk['attempts']=={'create':[0,1]} and sdk['model_pid']==after['pid']
    assert [r['status'] for r in sdk['requests']]==[200,201,201]
    assert [r['count'] for r in sdk['requests']]==[[],['0'],['1']]
    raw = first['exchange']
    assert raw['create-0.request']==raw['create-1.request']
    assert json.loads(raw['create-0.wire'])['id']!=json.loads(raw['create-1.wire'])['id']
    assert first['failure']==["AssertionError: ('create', 201)"]


def contracts():
    import re
    unit=read('unit.json.gz')
    reports=unit['contracts']
    assert reports['check----check.log']==''
    source=json.loads(reports['check----self-check.log'])
    assert source['inventory_current'] and not source['errors'] and source['mutation_checks']==41
    assert len(reports)==len(unit['jobs'])==8
    count=0
    for command in unit['jobs']:
        test=Path(command[-1])
        log=reports['check-'+test.parent.name+'-'+test.name+'.log']
        if test.suffix=='.py':
            assert log.rstrip().endswith('OK')
            count+=int(re.search(r'Ran (\d+) tests',log)[1])
    assert count==140
    log=reports['check-serve_gateway-test_gateway.py.log']
    for mode in ('native','nginx'):
        assert re.search(f'test_{mode}_session_retry_headers .* ok$',log,re.M)
    for file in ['serve-openapi-v1.json','serve-openapi-bundle-v1.json']:
        paths=read(file,ROOT/'docs')['paths']
        for suffix in ('','/{session_id}','/{session_id}/events'):
            op=paths['/v1/agents/sessions'+suffix]['post']
            header,=[p for p in op['parameters'] if p['name']=='X-Stainless-Retry-Count']
            assert header['in']=='header' and not header['required']
            assert header['schema']==dict(type='integer',minimum=0,maximum=2**32-1)
            assert op['responses']['409']['headers']['X-Should-Retry']['schema']['enum']==['false']
            assert 'stored_write_outcome_unknown' in op['responses']['409']['description']


def business(live):
    result=live['business']
    assert result['model_pid']==live['pid'] and result['sdk']=='3.55.1' and result['status']=='PASS'
    labels=('create','update','cancel','unknown-cancel','result')
    assert result['attempts']=={k:[0,1] for k in labels}
    mock=read('sdk-requests.json')
    assert mock['version']==result['sdk'] and mock['reports'].keys()==set(labels)
    for k, (first,second) in mock['reports'].items():
        assert first['count']=='0' and second==dict(first,count='1')
        assert first['key']=={'result':'once','unknown-cancel':'unseen'}.get(k)
    wire, sent=read('wire.json.gz'),read('requests.json.gz')
    assert not any(s in str([wire,sent]) for s in ('Bearer ','gateway_token','cancel_token'))
    body={k[:-5]:json.loads(v) if v else None for k,v in wire.items()}
    post={k[:-8]:json.loads(v) for k,v in sent.items()}
    rows={v['name']:v for v in result['requests']}
    assert rows.keys()==body.keys() and len(wire)==len(result['requests'])==len(rows)==25
    assert post.keys()=={k for k,r in rows.items() if r['method']=='POST'} and len(sent)==15
    sid,tid=result['session'],result['turn']
    base='/v1/agents/sessions'
    target=base+'/'+sid
    ep=target+'/events'
    unknown={'create-1','update-1','cancel-1','unknown-cancel-1','absent','new-key'}
    conflict={'conflict','cancel-conflict'}
    keys={'begin':'first-message','unknown-cancel-1':'unseen',
          **{k:'once' for k in ('new-key','result-0','result-1','conflict','cancel-conflict','peer')}}
    for k,r in rows.items():
        count=(['0'] if k.endswith('-0') or k=='begin' else ['2'] if k in ('absent','new-key')
               else ['1'] if k.endswith('-1') or k in conflict or k=='peer' else [])
        url=('/v1/capabilities' if k=='capabilities' else base if k in ('check-one','create-0','create-1')
             else target+'/turns' if k=='turns' else target+'/turns/'+tid+'/items' if k=='items'
             else ep if k in post and k not in ('update-0','update-1','newer') else target)
        status=(409 if k in unknown|conflict else 404 if k=='peer' else 201 if k=='create-0'
                else 202 if k in ('begin','result-0','result-1') else 200)
        assert r==dict(name=k,method='POST' if k in post else 'GET',path=url,
                       status=status,count=count,key=keys.get(k),tenant='beta' if k=='peer' else 'alpha',
                       retry=['false'] if k in unknown else [])
        if k in unknown:
            assert body[k]['error']['code']=='stored_write_outcome_unknown'
        if k in conflict:
            assert body[k]['error']['code']=='idempotency_key_conflict'
        if status==202:
            assert wire[k+'.wire']==''
    assert body['capabilities']['agent_session_write_retry']==dict(
        header='X-Stainless-Retry-Count',create='reject',update='reject',
        events='receipt_only',event_key='Idempotency-Key',cancel='original_target',
        missing_receipt='stored_write_outcome_unknown')
    for operation in ('create','update','result'):
        assert sent[operation+'-0.request']==sent[operation+'-1.request']
    assert body['create-0']['id']==sid and body['create-0']['status']=='idle'
    assert not body['check-one']['has_more'] and [s['id'] for s in body['check-one']['data']]==[sid]
    assert body['update-0']['metadata']==post['update-1']['metadata']==dict(stage='old')
    assert post['newer']['metadata']==body['newer']['metadata']==body['settings']['metadata']==dict(stage='new')
    pending=body['pending2']
    assert body['pending0']['status']==body['pending1']['status']=='in_progress'
    assert pending['status']==body['preserved']['status']=='requires_action'
    action,=pending['required_actions']
    assert body['preserved']['required_actions']==[action] and action['turn_id']==tid
    assert action['type']=='function_call' and action['arguments']=={} and action['name']=='read_release_record'
    cancel=dict(events=[dict(type='agent.session.input.cancel')])
    assert post['cancel-1']==post['unknown-cancel-1']==post['cancel-conflict']==cancel
    src=(HERE.parent/'serve-combined-delivery-20261217/issued.json').read_bytes()
    assert sha256(src).hexdigest()==result['record_sha256'] and result['tool_reads']==1
    assert json.loads(src)['publication']['publication_revision']==result['revision']==794
    assert post['absent']==post['new-key']==post['peer']==post['result-1']
    event,=post['result-0']['events']
    assert event['type']=='agent.session.input.tool_result' and event['turn_id']==tid and event['success']
    assert post['conflict']==dict(events=[dict(event,output='other')])
    assert body['end0']['status']=='idle' and body['end0']['required_actions']==[]
    assert body['end0']['metadata']==dict(stage='new')
    assert not body['turns']['has_more'] and not body['items']['has_more']
    turn,=body['turns']['data']
    assert turn['id']==tid and turn['status']=='completed'
    user,call,saved,answer=body['items']['data']
    assert all(i['turn_id']==tid and i['status']=='completed' for i in body['items']['data'])
    assert user['role']=='user' and user['content']==post['begin']['events'][0]['input'][0]['content']
    assert call['type']=='function_call' and call['name']==action['name'] and call['arguments']=={}
    assert result['call']==action['call_id']==event['call_id']==call['call_id']==saved['call_id']
    assert saved['type']=='function_call_output' and saved['output']==event['output']
    assert json.loads(saved['output'])==dict(publication_revision=794)
    reply,=answer['content']
    assert answer['role']=='assistant' and reply['type']=='output_text'
    assert reply['text'].strip()==result['answers']['revision']=='794'


if __name__=='__main__':
    d=read('observation.json.gz')
    service(d)
    failure(d['after'])
    build(d['after'])
    contracts()
    business(d['after'])
    print('Verified failed ingress, corrected TLS retry handling, tool history and cleanup.')
