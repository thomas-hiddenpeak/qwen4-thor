"""Verify the deferred network access across two processes in one private Thor lease."""
from pathlib import Path
import gzip
import hashlib
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify():
    baseline=HERE.parent/'serve-batch-files-20261220'/'review'
    old=read(baseline/'native.json')
    new=read(HERE/'native.json')
    assert read(HERE/'device.json')==read(baseline/'device.json')
    assert (old['engine'],old['server'],old['protocol'])==(new['prior'],new['prior_server'],new['prior_protocol'])
    a=read(baseline/'sources.json.gz')
    b=read(HERE/'sources.json.gz')
    assert len(a)==len(b)==1157 and a.keys()==b.keys()
    assert sha(gzip.decompress((HERE/'sources.json.gz').read_bytes()))==new['source_manifest']
    assert new['changed']=={k:[v,b[k]] for k,v in a.items() if v!=b[k]}
    assert len(new['objects'])==129 and set(new['changed'])==set(["include/q4t/server/file_expansion.h","src/server/file_expansion.cpp","src/server/responses_execution_inputs.cpp","src/server/responses_execution.cpp"])
    for k,(before,after) in new['changed'].items():
        assert a[k]==before and sha((ROOT/k).read_bytes())==after
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    main='CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained']=={**old['retained'],'libq4t_server.a':new['server'],main:new['objects'][main]}
    ingress=read(HERE/'ingress.json')
    assert ingress==read(baseline/'ingress.json')
    for row in ingress['objects'].values():
        for k,v in row['inputs'].items():
            assert sha((ROOT/k).read_bytes())==v
    host=read(HERE/'host.json.gz')
    assert host['audit']['mutation_checks']==41 and not host['audit']['errors']
    for k,source in host['drivers'].items():
        compile(source,k,'exec')
    for name in ['business.py','rates.py']:
        compile((HERE/name).read_bytes(),name,'exec')
    program='tests/server_responses_program_execution_test.cpp'
    sources='tests/server_file_source_test.cpp'
    entry=(HERE/'entry.cpp').read_text()
    assert entry==(HERE/'first-entry.cpp').read_text()
    names=re.findall(r'"(responses_\w+)"',entry)
    covered=re.findall(r'"(file_source_\w+)"',(HERE/'rates.cpp').read_text())
    assert len(names)==len(set(names))==21
    assert len(covered)==len(set(covered))==7
    failure='responses_program_api_batch_remote_after_proof'
    embedded=host['embedded']
    for label,pin,selected,code,log in [
        ('embedded',old,names,embedded['embedded-test.cpp'],embedded['embedded.log']),
        ('first',old,names,host['first_test'],host['first']),
        ('units',new,names,(ROOT/program).read_text(),host['units']),
        ('rates',new,covered,(ROOT/sources).read_text(),(HERE/'rates.log').read_text())]:
        link=json.loads(embedded['embedded-link.json']) if label=='embedded' else read(HERE/(label+'-link.json'))
        assert (link['engine'],link['manifest'])==(pin['engine'],pin['source_manifest'])
        assert all(v==pin['retained'][k] for k,v in link['linked'].items())
        assert link['linked']['libq4t_server.a']==pin['server']
        driver,test=('rates.cpp',sources) if label=='rates' else ('entry.cpp',program)
        assert link['inputs']=={driver:sha((HERE/driver).read_bytes()),test:sha(code.encode())}
        failed={failure} if pin==old else set()
        assert set(re.findall(r'^\[FAIL\] (\w+)$',log,re.M))==failed
        assert sorted(re.findall(r'^\[PASS\] (\w+)$',log,re.M))==sorted(set(selected)-failed)
        assert f'{len(selected)} tests, {len(selected)-len(failed)} passed, {len(failed)} failed, 0 skipped' in log
    assert '!batch.inline_input.IsNull()' in embedded['embedded.log']
    assert '400 invalid_program_state input[5].output[0].file_url' in host['first']
    print('PASS fixture correction, previous replay rejection, 21 program and 7 file source cases')
    r=read(HERE/'review.json.gz')
    previous=r['native.json']
    ended=r['ended_native']
    assert {k for k,v in r['sources.json.gz'].items() if b[k]!=v}=={'src/server/responses_execution.cpp','src/server/file_expansion.cpp'}
    assert {k for k,v in r['ended_sources'].items() if b[k]!=v}=={'src/server/responses_execution.cpp'}
    original=r['fixture_before']
    assert original['link']['inputs'][program]==sha(r['expired']['code'].encode())
    assert original['link']['manifest']==new['source_manifest']
    assert original['link']['engine']==new['engine'] and original['log']==host['units']
    assert original['link']['linked']==read(HERE/'units-link.json')['linked']
    for name,pin in [('before',previous),('ended',ended),('expired',ended)]:
        stage=r[name]
        link=stage['link']
        assert link['engine']==pin['engine'] and link['manifest']==pin['source_manifest']
        assert link['inputs'][program]==sha(stage['code'].encode())
        assert all(v==pin['retained'][k] for k,v in link['linked'].items())
        log=stage['log']
        if name=='ended':
            assert '21 tests, 21 passed, 0 failed, 0 skipped' in log
        else:
            assert '21 tests, 20 passed, 1 failed, 0 skipped' in log
            assert '[FAIL] '+failure in log
            assert '403 file_fetch_target_denied input[5].output[0].file_url' in log
    check_device(previous,ingress,baseline,r)
    check_device(new,ingress,baseline)


def check_device(new,ingress,baseline,previous=None):
    def artifact(k):
        return previous[k] if previous else read(HERE/k)
    extended=previous is None
    before,after=artifact('https.json.gz')
    lock=artifact('lease.json')
    assert lock['status']=='COMPLETED' and lock['child_returncode']==0
    assert lock['lease_inherited_by_child'] and lock['compute_backend']=='nvml'
    session=lock['nvml_session']
    assert session['status']==session['shutdown']['status']=='OK' and session['worker_reaped']
    queries=before['queries']
    events=before['events']
    assert queries==after['queries'] and events==after['events']
    assert len(queries)==session['queries']==session['completed_queries']>1
    assert all(q['status']=='OK' and q['worker_pid']==session['worker_pid'] for q in queries)
    assert not queries[-1]['pids']
    assert events[0]['event']=='lease_acquired' and events[-1]['event']=='lease_released'
    assert events[-1]['status']=='COMPLETED' and events[-1]['monotonic']-events[0]['monotonic']<300
    checks=[e for e in events if e['event'] in ('monitor','preflight')]
    assert len(checks)==len(queries) and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)
    result=[]
    total=0
    protected=read(baseline/'https.json.gz')[0]['result']['protected']
    for stage,identity,count in ((before,new,2),(after,new,2)):
        r=stage['result']
        b=stage['business']
        assert r['status']==b['status']=='PASS' and r['business']==b
        assert r['pid']==b['model_pid'] and any(r['pid'] in q['pids'] for q in queries)
        assert (r['engine'],r['protocol'],r['ingress'])==(identity['engine'],identity['protocol'],ingress['binary'])
        assert r['starts']==1 and r['model_exit']==0 and r['ports_free'] and r['protected_unchanged']
        assert r['registered_revision']==794 and r['protected']==protected and len(protected)==13
        policy=r['file_policy']
        assert policy['version']==1 and policy['max_files']==2
        fetch=policy['fetch']
        assert fetch['allowed_hosts']==['localhost'] and fetch['allowed_networks']==['127.0.0.1/32','::1/128']
        assert not fetch['public_networks'] and not fetch['allow_http'] and fetch['timeout_ms']==3500
        assert r['observed_policy']==before['result']['observed_policy']
        ledger=stage['shutdown']
        assert ledger['enabled'] and not any(ledger[k] for k in (
            'poisoned','entries','charged_bytes','live_bytes','pending_bytes','unknown_bytes',
            'backend_failures','contract_failures'))
        wire={}
        for rec in b['requests']:
            name=rec['name']
            assert name not in wire
            src,reply=stage['messages'][name]
            assert rec['owner']==('beta' if name in ('cross-batch','foreign') else 'alpha')
            assert rec['actual']==rec['expected']==(404 if name in ('cross-batch','foreign','gone') else 200)
            assert rec['method']==('POST' if name in ('upload','input','batch') else 'DELETE' if name=='remove' else 'GET')
            for raw,key in [(src,'request'),(reply,'reply')]:
                if name in ('upload','input','errors','output') or '"redacted_sha256":' in raw:
                    assert re.fullmatch('[0-9a-f]{64}',rec[key])
                else:
                    assert sha(raw.encode())==rec[key]
            wire[name]=json.loads(reply)
        assert len(wire)==len(stage['messages'])<=18
        assert all(not v for stats in b['counts'].values() for key,v in stats.items() if not key.startswith('batch_'))
        total+=len(wire)
        result.append(wire)
    x,y=result
    counts=artifact('counts.json')
    start,stop,closed=counts['steps']
    assert start==dict(role='before',connections=0,requests=[])
    expected=['GET /foreground.txt HTTP/1.1','GET /background.txt HTTP/1.1']
    assert stop==dict(role='after',connections=2,requests=expected)
    assert closed==dict(stop,role='closed') and fetch['ports']==[counts['port']]
    assert before['result']['pid']!=after['result']['pid']
    assert before['business']['pending_id']==after['business']['pending_id']==x['batch']['id']
    assert x['wait1']['request_counts']==dict(total=5+extended,completed=1,failed=0)
    assert x['wait1']['status']=='in_progress' and before['business']['waiting'][0]['rate_waiting']==1
    assert x['remove']['deleted'] and x['upload']['id']==x['remove']['id']
    assert x['upload']['filename']=='proof.gdoc'
    doc=json.loads(before['messages']['upload'][0])['content']
    assert json.loads(doc)=={'url':'https://docs.google.com/document/d/q4tapproved/edit'}
    raw=json.loads(before['messages']['input'][0])
    assert [r['custom_id'] for r in raw]==['anchor','wrong']+(['ended'] if extended else [])+['foreground','shortcut','background']
    for row in raw[1:]:
        body=row['body']
        key=row['custom_id']
        part,=body['input'][7]['output']
        if key=='shortcut':
            assert part==dict(type='input_file',file_id=x['upload']['id'])
        else:
            url=f"https://localhost:{counts['port']}/{key}.txt"
            assert part==dict(type='input_file',file_url=url)
        assert body.get('background',False)==(key=='background')
        import base64
        csv=base64.b64decode(body['input'][5]['output'][0]['file_data'],validate=True)
        assert (b'219' in csv)==(key!='wrong') and (b'220' in csv)==(key=='wrong')
    target='/v1/batches/'+x['batch']['id']
    polls=[rec for rec in after['business']['requests'] if rec['name'].startswith('poll')]
    assert all(p['path']==target for p in polls)
    end=y[polls[-1]['name']]
    assert end['status']=='completed' and end['request_counts']==dict(total=5+extended,completed=3,failed=2+extended)
    rows={row['custom_id']:row['response'] for row in y['output']+y['errors']}
    assert len(rows)==5+extended and len(y['output'])==3 and len(y['errors'])==2+extended
    if extended:
        ended=raw[2]['body']['input']
        assert ended[8]['type']=='program_output' and ended[8]['status']=='completed'
        assert ended[8]['call_id']==ended[3]['call_id']==ended[7]['caller']['caller_id']
        assert rows['ended']['status_code']==400
        error=rows['ended']['body']['error']
        assert error['code']=='invalid_program_state' and error['param']=='input[7].output[0].file_url'
    for name,status,code,param in [('wrong',400,'invalid_program_state','input[6]'),
                                  ('shortcut',403,'file_fetch_target_denied','input[7].output[0].file_id')]:
        error=rows[name]['body']['error']
        assert rows[name]['status_code']==status and error['code']==code and error['param']==param
    for name,value in [('anchor',42),('foreground',{'declared':219}),('background',{'declared':219})]:
        body=rows[name]['body']
        assert body['status']=='completed' and rows[name]['status_code']==200
        answer,=[p['text'] for msg in body['output'] if msg['type']=='message'
                 for p in msg['content'] if p['type']=='output_text']
        assert json.loads(answer)==after['business']['answers'][name]==value
        assert body['usage']['total_tokens']==(90 if name=='anchor' else 1414)
        assert 'batch_fetch_sha256' not in json.dumps(body)
    assert y['read']['output']==rows['background']['body']['output']
    a=before['business']['counts']['waiting1']
    b=after['business']['counts']['finish']
    assert a['batch_admitted_total']==1 and b['batch_admitted_total']==4+extended
    assert a['batch_reserved_tokens']==b['batch_reserved_tokens']==0
    assert a['batch_settled_tokens_total']==90 and b['batch_settled_tokens_total']==2*1414+(445+170)+(1+extended)*(441+117)
    assert end['usage']['total_tokens']==a['batch_settled_tokens_total']+b['batch_settled_tokens_total']==4091+extended*558
    assert end['usage']['input_tokens']==87+2*1224+445+(1+extended)*441
    assert end['usage']['output_tokens']==3+2*190+170+(1+extended)*117
    failed=read(HERE/'initial.json.gz')
    assert failed['lease']['status']=='COMMAND_FAILED' and failed['model_exit']==0
    assert 'AssertionError' in failed['failure'] and '2*1414+2*615' in failed['script']
    if not extended:
        assert failed['batch']['usage']==end['usage'] and failed['totals']==b
    assert failed['counts']['steps'][-1]==closed
    print('PASS 0 source connections at validation, two verified fetches, 2 model processes,',
          total, 'HTTPS calls and',end['usage']['total_tokens'],'Batch tokens')


if __name__=='__main__':
    verify()
