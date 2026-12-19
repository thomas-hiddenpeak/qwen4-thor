"""Verify the max_files change across two processes in one private Thor lease."""
from pathlib import Path
import gzip
import hashlib
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify():
    old=read(HERE.parent/'native.json')
    new=read(HERE/'native.json')
    original=read(HERE/'originals.json.gz')
    assert read(HERE/'device.json')==read(HERE.parent/'device.json')
    assert (old['engine'],old['server'],old['protocol'])==(new['prior'],new['prior_server'],new['prior_protocol'])
    a=read(HERE.parent/'sources.json.gz')
    b=read(HERE/'sources.json.gz')
    assert len(a)==len(b)==1157 and a.keys()==b.keys()
    assert sha(gzip.decompress((HERE/'sources.json.gz').read_bytes()))==new['source_manifest']
    assert new['changed']=={k:[v,b[k]] for k,v in a.items() if v!=b[k]}
    assert len(new['objects'])==132 and len(new['changed'])==6
    for k,(before,after) in new['changed'].items():
        assert sha(original[k].encode())==before and sha((ROOT/k).read_bytes())==after
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    main='CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained']=={**old['retained'],'libq4t_server.a':new['server'],main:new['objects'][main]}
    ingress=read(HERE/'ingress.json')
    assert ingress==read(HERE.parent/'ingress.json')
    for row in ingress['objects'].values():
        for k,v in row['inputs'].items():
            assert sha((ROOT/k).read_bytes())==v
    host=read(HERE/'host.json.gz')
    assert host['audit']['mutation_checks']==41 and not host['audit']['errors']
    for k,source in host['drivers'].items():
        compile(source,k,'exec')
    for name in ['business.py','rates.py']:
        compile((HERE/name).read_bytes(),name,'exec')
    for runner,prev,last,n,failed,logs in (
        ('entry.cpp','first','units',20,'responses_program_api_batch_file_after_proof',
         (host['first'],host['units'])),
        ('rates.cpp','paid','rates',61,'batch_jobs_recovered_file_limit_rejects_only_the_affected_row',
         (host['paid'],(HERE/'rates.log').read_text()))):
        names=re.findall(r'"(\w+)"',(HERE/runner).read_text())
        assert len(set(names))==len(names)==n and failed in names
        for trial,log in zip((prev,last),logs):
            previous=trial==prev
            native=old if previous else new
            link=host['paid_link'] if trial=='paid' else read(HERE/(trial+'-link.json'))
            assert link['manifest']==native['source_manifest'] and link['engine']==native['engine']
            assert link['linked']['libq4t_server.a']==native['server']
            assert all(native['retained'][k]==v for k,v in link['linked'].items())
            assert runner in link['inputs']
            for k,value in link['inputs'].items():
                if previous and k=='tests/server_responses_program_execution_test.cpp':
                    raw=host['first_test'].encode()
                elif previous and k=='tests/server_batch_jobs_test.cpp':
                    raw=host['first_jobs'].encode()
                else:
                    raw=((ROOT if '/' in k else HERE)/k).read_bytes()
                assert sha(raw)==value
            assert set(re.findall(r'^\[FAIL\] (\w+)$',log,re.M))==({failed} if previous else set())
            assert sorted(re.findall(r'^\[PASS\] (\w+)$',log,re.M))==sorted(set(names)-({failed} if previous else set()))
            assert f'{n} tests, {n-int(previous)} passed, {int(previous)} failed, 0 skipped' in log
    assert '503 response_prepared_inputs_invalid' in host['first']
    print('PASS original 503 and retry loop, 20 program and 61 job, policy and recovery cases')
    check_device(old,new,ingress)


def check_device(old,new,ingress):
    before,after=read(HERE/'https.json.gz')
    lock=read(HERE/'lease.json')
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
    protected=read(HERE.parent/'https.json.gz')[0]['result']['protected']
    for stage,identity,count in ((before,old,3),(after,new,2)):
        r=stage['result']
        b=stage['business']
        assert r['status']==b['status']=='PASS' and r['business']==b
        assert r['pid']==b['model_pid'] and any(r['pid'] in q['pids'] for q in queries)
        assert (r['engine'],r['protocol'],r['ingress'])==(identity['engine'],identity['protocol'],ingress['binary'])
        assert r['starts']==1 and r['model_exit']==0 and r['ports_free'] and r['protected_unchanged']
        assert r['registered_revision']==794 and r['protected']==protected and len(protected)==13
        assert r['file_policy']==dict(version=1,max_files=count)
        assert sha((json.dumps(r['file_policy'],indent=2)+'\n').encode())==r['observed_policy']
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
        assert len(wire)==len(stage['messages'])<=14
        assert all(not v for stats in b['counts'].values() for key,v in stats.items() if not key.startswith('batch_'))
        total+=len(wire)
        result.append(wire)
    x,y=result
    assert before['result']['pid']!=after['result']['pid']
    assert before['business']['pending_id']==after['business']['pending_id']==x['batch']['id']
    assert x['wait1']['request_counts']==dict(total=5,completed=1,failed=0)
    assert x['wait1']['status']=='in_progress' and before['business']['waiting'][0]['rate_waiting']==1
    assert x['remove']['deleted'] and x['upload']['id']==x['remove']['id']
    raw=json.loads(before['messages']['input'][0])
    assert [r['custom_id'] for r in raw]==['anchor','large','large-bg','accepted','tail']
    for row,count in zip(raw[1:4],[2,2,1]):
        body=row['body']
        assert body['input'][7]['output']==[dict(type='input_file',file_id=x['upload']['id'])]*count
        assert body.get('background',False)==(row['custom_id']!='large')
    target='/v1/batches/'+x['batch']['id']
    polls=[rec for rec in after['business']['requests'] if rec['name'].startswith('poll')]
    assert all(p['path']==target for p in polls)
    end=y[polls[-1]['name']]
    assert end['status']=='completed' and end['request_counts']==dict(total=5,completed=3,failed=2)
    rows={row['custom_id']:row['response'] for row in y['output']+y['errors']}
    assert len(rows)==5 and len(y['output'])==3 and len(y['errors'])==2
    for name in ('large','large-bg'):
        error=rows[name]['body']['error']
        assert rows[name]['status_code']==413 and error['code']=='file_input_capacity_exceeded'
        assert error['param']=='input[7].output[1].file_id'
    for name,value in [('anchor',42),('accepted',{'declared':219}),('tail',42)]:
        body=rows[name]['body']
        assert body['status']=='completed' and rows[name]['status_code']==200
        answer,=[p['text'] for msg in body['output'] if msg['type']=='message'
                 for p in msg['content'] if p['type']=='output_text']
        assert json.loads(answer)==after['business']['answers'][name]==value
        assert body['usage']['total_tokens']==(1414 if name=='accepted' else 90)
    assert y['read']['output']==rows['accepted']['body']['output']
    a=before['business']['counts']['waiting1']
    b=after['business']['counts']['finish']
    assert a['batch_admitted_total']==1 and b['batch_admitted_total']==2
    assert a['batch_reserved_tokens']==b['batch_reserved_tokens']==0
    assert a['batch_settled_tokens_total']==90 and b['batch_settled_tokens_total']==1504
    assert end['usage']['total_tokens']==1594
    print('PASS max_files 3 to 2, 2 model processes,', total, 'HTTPS, errors at input[7].output[1].file_id, 1594 tokens')


if __name__=='__main__':
    verify()
