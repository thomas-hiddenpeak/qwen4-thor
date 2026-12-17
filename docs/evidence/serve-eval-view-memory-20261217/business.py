"""Two TLS clients, one managed backend, and a temporary private memory.high."""
from contextlib import closing
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd):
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
    def set_limit(value):
        assert value>=memory('current')+550*MIB
        raw=(str(value)+'\n').encode()
        os.lseek(limitfd,0,0)
        assert os.write(limitfd,raw)==len(raw) and memory('high')==value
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
        assert len(result['requests'])<20
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if data is not None:
            body=json.dumps(data,separators=(',',':')).encode()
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
            if path.endswith('/report') and expected==200:
                assert 'text/html' in reply.getheader('content-type')
                return raw.decode()
            value=json.loads(raw)
            if expected in (503,404):
                assert set(value)=={'error'}
                assert value['error']['code']==('eval_read_memory_exhausted' if expected==503 else 'object_not_found')
            return value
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
    definition=dict(name='Project record',data_source_config=dict(type='custom',
        item_schema=dict(type='object',properties=dict(count=dict(type='integer')),
                         required=['count']),include_sample_schema=True),
        testing_criteria=[dict(name='Count',type='string_check',input='{{sample.output_text}}',
                               operation='eq',reference='{{item.count}}')])
    content=[dict(item=dict(count=1,note=[0]*80),sample=dict(output_text=str(i%2+1))) for i in range(8)]
    source=dict(data_source=dict(type='jsonl',source=dict(type='file_content',content=content)))
    text='What is 17 + 25? Reply with just the number.'
    chat=dict(model=model,messages=[dict(role='user',content=text)],temperature=0,
              seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        row=ask('create','alpha',root,201,definition)
        runs=root+'/'+row['id']+'/runs'
        run=ask('start','alpha',runs,201,source)
        path=runs+'/'+run['id']
        outputs=path+'/output_items'
        for i in range(5):
            time.sleep(.35*2**i)
            detail=ask('poll'+str(i),'alpha',path,200)
            if detail['status'] not in ('queued','in_progress'):break
        assert detail['status']=='completed',detail.get('error')
        assert detail['result_counts']==dict(total=8,failed=4,passed=4,errored=0)
        original=ask('original','alpha',outputs,200)
        items=original['data']
        assert len(items)==8 and not original['has_more']
        assert [r['datasource_item_id'] for r in items]==list(range(8))
        assert [r['status'] for r in items]==['pass','fail']*4
        saved=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        for name,target in [('list',runs),('detail',path),('report',path+'/report'),('outputs',outputs)]:
            ask(name,'alpha',target,503)
        one=ask('first','alpha',outputs+'?limit=1',200)
        assert one['has_more'] and one['data']==items[:1]
        failed=ask('last-failed','alpha',outputs+'?status=fail&order=desc&limit=1',200)
        assert failed['has_more'] and failed['data']==items[-1:]
        ask('foreign','beta',outputs,404)
        guarded=idle('guarded')
        assert guarded['headroom']<guarded['optional']
        assert (saved['prompt'],saved['generated'])==(guarded['prompt'],guarded['generated'])
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['answers']={'online':choice['message']['content'].strip()}
        online=idle('online')
        assert online['generated']>guarded['generated']
        set_limit(initial)
        assert ask('recovered','alpha',outputs,200)==original
        assert ask('recovered-detail','alpha',path,200)==detail
        report=ask('recovered-report','alpha',path+'/report',200)
        assert run['id'] in report and 'Count' in report
        assert ask('recovered-list','alpha',runs,200)['data']==[detail]
        last=idle('complete')
        assert last['generated']==online['generated'] and len(result['requests'])<=20
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']=={'online':'42'} and choice['finish_reason']=='stop'
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
