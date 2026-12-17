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
    def ask(name,tenant,path,expected,data=None,media='application/json'):
        assert len(result['requests'])<56
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if data is not None:
            body=data if isinstance(data,bytes) else json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']=media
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
            value=json.loads(raw)
            if expected in (503,404):
                assert set(value)=={'error'}
                assert value['error']['code']==('file_list_memory_exhausted' if expected==503 else 'object_not_found')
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
    root='/v1/files'
    text='What is 17 + 25? Reply with just the number.'
    chat=dict(model=model,messages=[dict(role='user',content=text)],temperature=0,
              seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        created={}
        for index in range(40):
            boundary='q4t-page-'+str(index)
            purpose='evals' if index==3 else 'user_data'
            filename=str(index)+'-'+'p'*800+'.txt'
            start='--'+boundary+'\r\nContent-Disposition: form-data; name="'
            data=(start+'purpose"\r\n\r\n'+purpose+'\r\n'+start+'file"; filename="'+filename+'"\r\n'
                  'Content-Type: text/plain\r\n\r\nx\r\n--'+boundary+'--\r\n').encode()
            row=ask('create-'+str(index),'alpha',root,200,data,'multipart/form-data; boundary='+boundary)
            assert row['id'] not in created and row['filename']==filename and row['purpose']==purpose and row['bytes']==1
            created[row['id']]=row
        original=ask('original','alpha',root,200)
        items=original['data']
        assert not original['has_more'] and len(items)==len(created)==40
        assert {x['id']:x for x in items}==created
        assert original['first_id']==items[0]['id'] and original['last_id']==items[-1]['id']
        saved=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        ask('refused','alpha',root,503)
        one=ask('first','alpha',root+'?limit=1',200)
        assert one['has_more'] and one['data']==items[:1] and one['last_id']==items[0]['id']==one['first_id']
        cursor='?limit=2&after='+one['last_id']
        page=ask('later','alpha',root+cursor,200)
        assert page['has_more'] and page['data']==items[1:3]
        narrow=ask('filtered','alpha',root+'?purpose=evals',200)
        assert not narrow['has_more'] and narrow['data']==[r for r in items if r['purpose']=='evals']
        assert len(narrow['data'])==1
        empty=ask('peer','beta',root,200)
        assert empty['data']==[] and not empty['has_more']
        ask('foreign','beta',root+cursor,404)
        assert ask('item','alpha',root+'/'+items[0]['id'],200)==items[0]
        guarded=idle('guarded')
        assert guarded['headroom']<guarded['optional']
        assert (saved['prompt'],saved['generated'])==(guarded['prompt'],guarded['generated'])
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['answers']={'online':choice['message']['content'].strip()}
        online=idle('online')
        assert online['generated']>guarded['generated']
        set_limit(initial)
        assert ask('recovered','alpha',root,200)==original
        assert (out/'original.wire').read_bytes()==(out/'recovered.wire').read_bytes()
        last=idle('complete')
        assert last['generated']==online['generated'] and len(result['requests'])<=56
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
