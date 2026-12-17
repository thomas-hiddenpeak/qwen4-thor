"""Two TLS clients, one managed backend, and stored Evals outputs."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from decimal import Decimal
import os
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
    def ask(name,tenant,path,expected,data=None):
        assert len(result['requests'])<32
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if data is not None:
            body=data if isinstance(data,bytes) else json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']='application/json'
            (out/(name+'.request')).write_bytes(body)
        method='GET' if body is None else 'POST'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=reply.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,bytes=len(body or b'')))
            record()
            assert reply.status==expected,(name,reply.status,raw[:250])
            if path.endswith('/report'):
                return raw.decode()
            return json.loads(raw,parse_float=Decimal)
    def idle(label):
        for i in range(70):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or jobs['input_bytes'] or
                    jobs['input_reserved_bytes'] or r['optional']!=first['optional']):
                return r
            time.sleep(.08)
        raise AssertionError(r)
    def encode(value, edits):
        raw=json.dumps(value,separators=(',',':'))
        for key, number in edits.items():
            token='"'+key+'":"'+number+'"'
            assert raw.count(token)==1
            raw=raw.replace(token,'"'+key+'":'+number)
        return raw.encode()

    root='/v1/evals'
    first=watch('baseline')
    project={'project':'scope-check'}
    prompt='What is 17 + 25? Reply with just the number.'
    chat=dict(model=model,messages=[dict(role='user',content=prompt)],metadata=project,store=True,
              temperature=0,seed=42,max_tokens=32,reasoning_effort='none',stream=False)
    answer=ask('chat','alpha','/v1/chat/completions',200,chat)['choices'][0]['message']['content'].strip()
    top='0.75000000000000001'
    saved=dict(model=model,input=prompt,metadata=project,store=True,temperature=0,top_p=top,
               reasoning=dict(effort='none'),max_output_tokens=48)
    response=ask('record','alpha','/v1/responses',200,encode(saved,{'top_p':top}))
    assert response['status']=='completed' and response['top_p']==Decimal(top)
    created=str(response['created_at'])
    definition=ask('definition','alpha',root,201,dict(data_source_config=dict(type='logs',metadata=project),
        testing_criteria=[dict(name='Original',type='string_check',input='{{sample.output_text}}',
                               operation='eq',reference='{{item.output_text}}')]))
    runs=root+'/'+definition['id']+'/runs'
    def make(name,kind,filters,status):
        source=dict(type=kind,metadata=project,model=model,**filters)
        body=dict(data_source=dict(type='responses' if kind=='responses' else 'completions',
              source=source,model=model,input_messages=dict(type='item_reference',item_reference='item.input_trajectory'),
              sampling_params=dict(reasoning_effort='none',temperature=0,max_completion_tokens=48,seed=98)))
        return ask(name,'alpha',runs,status,encode(body,filters))
    for name,kind,key,bound in [('fraction','stored_completions','limit','0.5'),
        ('rounded','stored_completions','limit','1.00000000000000001'),
        ('overflow','responses','created_after','9223372036854775808'),
        ('negative','stored_completions','created_before','-9223372036854775809')]:
        error=make(name,kind,{key:bound},400)['error']
        assert error['param']=='data_source.source.'+key, error
    assert ask('empty','alpha',runs,200)['data']==[]
    idle('rejected')
    ready={}
    for name,kind,filters in [('zero','stored_completions',dict(limit='0.0')),
        ('near','responses',dict(top_p='0.75')),
        ('exact','responses',dict(top_p='75000000000000001e-17',created_after=created+'.0',created_before=created))]:
        ready[name]=runs+'/'+make(name,kind,filters,201)['id']
    ask('foreign','beta',ready['exact'],404)
    independent=ask('independent','beta','/v1/chat/completions',200,chat)
    result['answers']=dict(chat=answer,other=independent['choices'][0]['message']['content'].strip())
    for name,path in ready.items():
        for i in range(5):
            time.sleep(.3*2**i)
            run=ask(name+'-poll'+str(i),'alpha',path,200)
            if run['status'] not in ('queued','in_progress'):break
        assert run['status']=='completed',run.get('error')
        items=ask(name+'-page','alpha',path+'/output_items',200)['data']
        n=int(name=='exact')
        assert len(items)==n and run['result_counts']==dict(total=n,passed=n,failed=0,errored=0)
        if not n:
            assert run['per_model_usage'] is None
        else:
            assert items[0]['datasource_item']['id']==response['id']
            assert run['per_model_usage'][0]['invocation_count']==1
            result['answers']['stored']=items[0]['datasource_item']['output_text'].strip()
            result['answers']['sample']=items[0]['sample']['output'][0]['content'].strip()
    final=ask('listed','alpha',runs,200)
    assert {r['id'] for r in final['data']}=={p.rsplit('/',1)[1] for p in ready.values()}
    last=idle('complete')
    assert last['generated']>first['generated'] and counters()==events
    assert list(result['answers'].values())==['42']*4
    result.update(status='PASS')
    record()
    return result
