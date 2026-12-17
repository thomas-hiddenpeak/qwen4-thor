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
        row['ingestion']=json.loads(cfg)['vector_ingestion']
        row['embedding']=json.loads(cfg)['native_embedding_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    def ask(name,tenant,path,expected,data=None,media='application/json'):
        assert len(result['requests'])<29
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
                expected_code = ('object_reply_memory_exhausted' if name=='collection-ipc' else
                                 'vector_page_memory_exhausted' if expected==503 else 'object_not_found')
                assert value['error']['code']==expected_code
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
    def wait_ingestion(label,condition,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            code,cfg=get('/v1/config')
            assert code==200
            current=json.loads(cfg)['vector_ingestion']
            if condition(current):
                return watch(label)
            time.sleep(.15)
        raise AssertionError((label,current))
    root='/v1/vector_stores'
    batch=json.loads(next((out/'objects').glob('*.vector_store_batch.*.json')).read_bytes())['record']['data']['batch']
    group=root+'/'+batch['vector_store_id']
    paths={'collection':root,'members':group+'/files','batch':group+'/file_batches/'+batch['id']+'/files'}
    text='What is 17 + 25? Reply with just the number.'
    chat=dict(model=model,messages=[dict(role='user',content=text)],temperature=0,
              seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        before={}
        for role,path in paths.items():
            view=ask(role+'-full','alpha',path,200)
            before[role]=view
            items=view['data']
            assert not view['has_more'] and len(items)==(17 if role=='collection' else 16)
            assert view['first_id']==items[0]['id'] and view['last_id']==items[-1]['id']
            assert len({r['id'] for r in items})==len(items)
        assert before['batch']==before['members']
        assert all(r['status']=='cancelled' for r in before['batch']['data'])
        issued=Path(__file__).resolve().parents[2]/'docs/evidence/serve-combined-delivery-20261217/issued.json'
        pub=json.loads(issued.read_bytes())['publication']
        payload=json.dumps({k:pub[k] for k in ('publication_revision','status','engine')},separators=(',',':'))
        upload=('--q4t\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                '--q4t\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
                'Content-Type: text/plain\r\n\r\n'+payload+'\r\n--q4t--\r\n').encode()
        file=ask('upload','beta','/v1/files',200,upload,'multipart/form-data; boundary=q4t')
        saved=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        # Preserve the original 17-store request. Its private parse tree
        # crosses the IPC limit before the page projection is reached.
        ask('collection-ipc','alpha',root,503)
        for role,path in paths.items():
            items=before[role]['data']
            ask(role+'-refused','alpha',path+'?limit=16',503)
            one=ask(role+'-small','alpha',path+'?limit=1',200)
            assert one['has_more'] and one['data']==items[:1] and one['last_id']==items[0]['id']==one['first_id']
            cursor='?limit=2&after='+one['last_id']
            page=ask(role+'-later','alpha',path+cursor,200)
            assert page['has_more'] and page['data']==items[1:3]
            earlier=ask(role+'-earlier','alpha',path+'?limit=2&before='+items[3]['id'],200)
            assert earlier==page
            if role!='collection':
                empty=ask(role+'-none','alpha',path+'?filter=failed',200)
                assert not empty['data'] and not empty['has_more']
        empty=ask('peer','beta',root,200)
        assert empty['data']==[] and not empty['has_more']
        ask('foreign','beta',paths['members'],404)
        created=ask('enqueue','beta',root,200,dict(name='release',file_ids=[file['id']]))
        assert created['file_counts']['in_progress']==1
        item=root+'/'+created['id']+'/files/'+file['id']
        waiting=wait_ingestion('waiting',lambda j:j['memory_waiting']==1,10)
        assert waiting['ingestion']['memory_deferrals']>=1
        assert waiting['embedding']['load_attempts']==saved['embedding']['load_attempts']
        pending=ask('pending','beta',item,200)
        assert pending['status']=='in_progress' and pending['last_error'] is None
        guarded=idle('guarded')
        assert guarded['headroom']<guarded['optional']
        assert (saved['prompt'],saved['generated'])==(guarded['prompt'],guarded['generated'])
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['answers']={'online':choice['message']['content'].strip()}
        online=idle('online')
        assert online['generated']>guarded['generated']
        set_limit(initial)
        for role,path in paths.items():
            assert ask(role+'-recovered','alpha',path,200)==before[role]
            assert (out/(role+'-full.wire')).read_bytes()==(out/(role+'-recovered.wire')).read_bytes()
        drained=wait_ingestion('drained',lambda j:j['owned']==0,75)
        assert not drained['ingestion']['memory_waiting']
        done=ask('done','beta',item,200)
        assert done['status']=='completed' and done['usage_bytes']>0
        parts=ask('content','beta',item+'/content',200)
        assert len(parts['data'])==1 and parts['data'][0]['text']==payload
        records=[json.loads(p.read_bytes())['record']['data'] for p in (out/'objects').glob('*.vector_store_file.*.json')]
        matched=[r for r in records if r['file']['id']==file['id']]
        assert len(matched)==1 and matched[0]['job']['attempts']==1
        result['ingestion_attempts']=matched[0]['job']['attempts']
        last=idle('complete')
        assert last['generated']==online['generated'] and len(result["requests"])==29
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
