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
        assert len(result["requests"])<15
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
                expected_code = "vector_read_memory_exhausted" if expected==503 else "object_not_found"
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
    chat=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],temperature=0,
              seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        issued=Path(__file__).resolve().parents[2]/'docs/evidence/serve-combined-delivery-20261217'
        pub=json.loads((issued/'issued.json').read_bytes())['publication']
        payload=(issued/'registration/README.md').read_text()
        assert pub['publication_revision']==794 and pub['primary'][:12] in payload
        upload=('--q4t\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
                '--q4t\r\nContent-Disposition: form-data; name="file"; filename="release.txt"\r\n'
                'Content-Type: text/plain\r\n\r\n'+payload+'\r\n--q4t--\r\n').encode()
        file=ask('upload','alpha','/v1/files',200,upload,'multipart/form-data; boundary=q4t')
        strategy={'type':'static','static':{'max_chunk_size_tokens':170,'chunk_overlap_tokens':12}}
        created=ask('enqueue','alpha',root,200,dict(name='release',file_ids=[file['id']],chunking_strategy=strategy))
        assert created['file_counts']['in_progress']==1
        group=root+'/'+created['id']
        item=group+'/files/'+file['id']
        content=item+'/content'
        search=group+'/search'
        drained=wait_ingestion('drained',lambda j:j['turns']>first['ingestion']['turns'] and j['owned']==0,85)
        done=ask('done','alpha',item,200)
        assert done['status']=='completed' and done['usage_bytes']>0,done.get('last_error')
        result['index_bytes']=done['usage_bytes']
        parts=ask('content','alpha',content,200)
        assert len(parts['data'])==1 and parts['data'][0]['text']==payload
        query=dict(query='rev794 已登记，设备保持停止。主包',max_num_results=4)
        hits=ask('search','alpha',search,200,query)
        assert hits['data'] and not hits['has_more'] and hits['search_query']==[query['query']]
        assert all(r['file_id']==file['id'] and r['content'][0]['text'] in payload for r in hits['data'])
        assert any(pub['primary'][:12] in r['content'][0]['text'] for r in hits['data'])
        filtered=dict(query,filters=dict(type='eq',key='absent',value='no-match'))
        empty=ask('filtered','alpha',search,200,filtered)
        assert empty['data']==[]
        saved=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        ask('foreign','beta',search,404,query)
        ask('foreign-content','beta',content,404)
        ask('content-refused','alpha',content,503)
        ask('search-refused','alpha',search,503,query)
        ask('rewrite-refused','alpha',search,503,dict(query,rewrite_query=True))
        assert ask('filtered-low','alpha',search,200,filtered)==empty
        guarded=idle('guarded')
        assert guarded['headroom']<guarded['optional']
        assert (saved['prompt'],saved['generated'])==(guarded['prompt'],guarded['generated'])
        assert saved['embedding']['load_attempts']==guarded['embedding']['load_attempts']
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['answers']={'online':choice['message']['content'].strip()}
        online=idle('online')
        assert online['generated']>guarded['generated']
        set_limit(initial)
        assert ask('content-recovered','alpha',content,200)==parts
        assert ask('search-recovered','alpha',search,200,query)==hits
        for role in ('content','search'):
            assert (out/(role+'.wire')).read_bytes()==(out/(role+'-recovered.wire')).read_bytes()
        last=idle('complete')
        assert last['generated']==online['generated'] and len(result["requests"])==15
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
