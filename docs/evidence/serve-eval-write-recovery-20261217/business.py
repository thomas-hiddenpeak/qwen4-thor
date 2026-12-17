"""Two TLS clients, one managed backend, and stored Evals outputs."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf):
    result=dict(model_pid=proc.pid,ingress_pid=ingress.pid,observations=[])
    context=ssl.create_default_context(cafile=ca)
    def record():
        (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    def memory(key):return int((leaf/('memory.'+key)).read_text())
    def counters():
        return {k:int(v) for k,v in (s.split() for s in (leaf/'memory.events').read_text().splitlines())}
    def check():
        assert proc.poll() is None and get('/readyz')[0]==200
        assert Path('/proc',str(proc.pid),'cgroup').read_text().strip()=='0::/'+str(leaf.relative_to('/sys/fs/cgroup'))
    def watch(label):
        check()
        assert ingress.poll() is None
        status,buf=get('/metrics')
        assert status==200
        def metric(key):
            m=re.search(rb'^q4t_'+key.encode()+rb' ([0-9.eE+-]+)$',buf,re.M)
            assert m,key
            return int(float(m[1]))
        assert b'Reserved application body bytes (192 MiB cap).' in buf
        assert b'Shared reservations for large application bodies, JSON parsing' in buf
        current=memory('current')
        assert memory('max')==24576*MIB
        row=dict(label=label,ready=200,current=current,hard=memory('max'),limit=memory('high'),headroom=memory('high')-current,
                 events=counters(),optional=metric('optional_memory_reserved_bytes'),body=metric('request_body_bytes'),
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),
                 started=metric('structured_workers_started_total'),
                 reaped=metric('structured_workers_reaped_total'),
                 active=metric('structured_workers_active'),
                 refused=metric('structured_resource_exhausted_total'))
        status,cfg=get('/v1/config')
        assert status==200
        row['jobs']=json.loads(cfg)['responses_background']
        row['objects']=json.loads(cfg)['application_state_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    def ask(name,tenant,path,expected,data=None,*,key=None,retry=None,lose=False,delete=False):
        assert len(result['requests'])<30
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if key:headers['Idempotency-Key']=key
        if retry:headers['X-Stainless-Retry-Count']=str(retry)
        if data is not None:
            body=data if isinstance(data,bytes) else json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']='application/json'
            (out/(name+'.request')).write_bytes(body)
        method='DELETE' if delete else 'GET' if body is None else 'POST'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=b'' if lose else reply.read(1<<20)
            reply.close()
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,bytes=len(body or b''),test_key=key,retry=retry,
                body_consumed=not lose,should_retry=reply.getheader('X-Should-Retry')))
            record()
            assert reply.status==expected,(name,reply.status,raw[:250])
            if expected==409:assert reply.getheader('X-Should-Retry')=='false'
            if not lose:return json.loads(raw)
    def idle(label):
        for i in range(70):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or jobs['input_bytes'] or
                    jobs['input_reserved_bytes'] or r['optional']!=first['optional']):
                return r
            time.sleep(.08)
        raise AssertionError(r)
    root='/v1/evals'
    first=watch('baseline')
    capabilities=ask('capabilities','alpha','/v1/capabilities',200)
    info=capabilities['evals']['write_receipts']
    assert info['lookup_field']=='q4t_replay_only' and info['retention_seconds']==86400
    def lookup(data):return dict(data,q4t_replay_only=True)
    def denial(name,path,data,key,code,who='alpha',retry=None):
        error=ask(name,who,path,409,data,key=key,retry=retry)['error']
        assert error['code']==code,error
    project={'project':'scope-check'}
    prompt='What is 17 + 25? Reply with just the number.'
    saved=dict(model=model,input=prompt,metadata=project,store=True,temperature=0,top_p=0.75,
               reasoning=dict(effort='none'),max_output_tokens=48)
    response=ask('record','alpha','/v1/responses',200,saved)
    assert response['status']=='completed'
    definition=dict(data_source_config=dict(type='logs',metadata=project),
        testing_criteria=[dict(name='Original',type='string_check',input='{{sample.output_text}}',
                               operation='eq',reference='{{item.output_text}}')])
    unknown='stored_write_outcome_unknown'
    denial('no-receipt',root,lookup(definition),'create',unknown)
    ask('missing-key','alpha',root,400,lookup(definition))
    ask('create','alpha',root,201,definition,key='create',lose=True)
    restored=ask('create-lookup','alpha',root,200,lookup(definition),key='create')
    target=root+'/'+restored['id']
    denial('foreign-lookup',root,lookup(definition),'create',unknown,'beta')
    denial('no-key-retry',root,definition,None,unknown,retry=1)
    denial('new-key-retry',root,definition,'other',unknown,retry=1)
    edit={'name':'first'}
    ask('edit','alpha',target,200,edit,key='edit',lose=True)
    newer=ask('latest','alpha',target,200,{'name':'second'},key='latest')
    assert newer['name']=='second'
    assert ask('edit-lookup','alpha',target,200,lookup(edit),key='edit')==newer
    denial('different',target,{'name':'third'},'edit','idempotency_key_conflict')
    assert ask('create-retry','alpha',root,200,definition,key='create',retry=1)==newer
    assert ask('definitions','alpha',root,200)['data']==[newer]
    runs=target+'/runs'
    data=dict(data_source=dict(type='responses',source=dict(type='responses',metadata=project,
             model=model,top_p=0.75),model=model,input_messages=dict(type='item_reference',
             item_reference='item.input_trajectory'),sampling_params=dict(reasoning_effort='none',
             temperature=0,max_completion_tokens=48,seed=98)))
    denial('different-target',runs,data,'create','idempotency_key_conflict')
    ask('run','alpha',runs,201,data,key='run',lose=True)
    receipt=ask('run-lookup','alpha',runs,200,lookup(data),key='run')
    assert receipt['eval_id']==newer['id']
    path=runs+'/'+receipt['id']
    for i in range(4):
        time.sleep(.6*2**i)
        finished=ask('poll'+str(i),'alpha',path,200)
        if finished['status'] not in ('queued','in_progress'):break
    assert finished['status']=='completed',finished.get('error')
    assert finished['result_counts']==dict(total=1,passed=1,failed=0,errored=0)
    assert finished['per_model_usage'][0]['invocation_count']==1
    items=ask('outputs','alpha',path+'/output_items',200)['data']
    assert len(items)==1 and items[0]['datasource_item']['id']==response['id']
    done=idle('graded')
    assert ask('run-retry','alpha',runs,200,data,key='run',retry=1)==finished
    assert ask('run-final','alpha',runs,200,lookup(data),key='run')==finished
    assert ask('listed','alpha',runs,200)['data']==[finished]
    ask('foreign','beta',path,404)
    ask('delete','alpha',path,200,delete=True)
    denial('deleted',runs,lookup(data),'run','stored_result_unavailable')
    replayed=idle('replayed')
    assert done['generated']==replayed['generated'] and done['prompt']==replayed['prompt']
    chat=dict(model=model,messages=[dict(role='user',content=prompt)],temperature=0,
              seed=42,max_tokens=32,reasoning_effort='none',stream=False)
    independent=ask('independent','beta','/v1/chat/completions',200,chat)
    result['answers']=dict(stored=items[0]['datasource_item']['output_text'].strip(),
        sample=items[0]['sample']['output'][0]['content'].strip(),
        other=independent['choices'][0]['message']['content'].strip())
    last=idle('complete')
    assert last['generated']>replayed['generated']>first['generated'] and counters()==events
    assert list(result['answers'].values())==['42']*3
    result.update(status='PASS')
    record()
    return result
