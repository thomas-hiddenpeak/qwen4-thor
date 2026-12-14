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
    def ask(name,tenant,path,expected,payload=None):
        with closing(HTTPSConnection('127.0.0.1',port,timeout=60,context=context)) as conn:
            method='GET' if payload is None else 'POST'
            conn.request(method,path,payload,{'Authorization':'Bearer '+keys[tenant],
                                              'Content-Type':'application/json'})
            response=conn.getresponse()
            raw=response.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                                           status=response.status,bytes=len(payload or b'')))
            record()
            assert response.status==expected,(name,response.status,raw[:260])
            return json.loads(raw)
    def idle(label):
        end=time.monotonic()+5
        for i in range(100):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (jobs['owned'] or r['body'] or r['active'] or
                    jobs['input_bytes'] or jobs['input_reserved_bytes'] or
                    r['optional']!=first['optional']):
                return jobs
            if time.monotonic()>end:break
            time.sleep(.06)
        raise AssertionError(r)
    import base64, hashlib
    repo=Path(__file__).resolve().parents[2]
    path='docs/HISTORY_STATUS_2026-09-24_CORRECTNESS.md'
    doc=(repo/path).read_bytes()
    encoded=base64.b64encode(doc).decode()
    assert 96*1024<len(encoded)<192*1024
    result.update(document=path,bytes=len(doc),encoded=len(encoded),sha256=hashlib.sha256(doc).hexdigest())
    text='What is 17 + 25? Reply with just the number.'
    chat=json.dumps(dict(model=model,messages=[dict(role='user',content=text)],
                         temperature=0,seed=42,max_tokens=32,
                         chat_template_kwargs=dict(enable_thinking=False),stream=False)).encode()
    large=json.dumps(dict(items=[dict(role='user',content=[
        dict(type='input_file',filename=Path(path).name,file_data=encoded)])])).encode()
    tiny=json.dumps(dict(items=[dict(role='user',content='q4t record')])).encode()
    for name,data in [('create',large),('tiny',tiny),('chat',chat)]:
        (out/(name+'.json')).write_bytes(data)
    def verify(page):
        assert len(page['data'])==1 and page['has_more'] is False
        part=page['data'][0]['content'][0]
        assert part['type']=='input_file' and part['filename']==Path(path).name
        assert part['file_data']==encoded and base64.b64decode(part['file_data'],validate=True)==doc
        assert '_q4t_application_payload' not in json.dumps(page)
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        root='/v1/conversations'
        large_id=ask('create','alpha',root,200,large)['id']
        small_id=ask('tiny','alpha',root,200,tiny)['id']
        assert large_id!=small_id
        items=root+'/'+large_id+'/items'
        control=root+'/'+small_id+'/items'
        baseline=ask('baseline','alpha',items,200)
        verify(baseline)
        idle('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert low['headroom']<low['optional']
        denied=ask('denied','alpha',items,503)
        result['rejection']=denied['error']['code']
        assert result['rejection']=='object_reply_memory_exhausted' and 'data' not in denied
        idle('rejected')
        foreign=ask('foreign','beta',items,404)
        assert 'error' in foreign and 'data' not in foreign
        small=ask('small','alpha',control,200)
        assert len(small['data'])==1 and 'q4t record' in json.dumps(small)
        choice=ask('online','beta','/v1/chat/completions',200,chat)['choices'][0]
        result['arithmetic']=choice['message']['content'].strip()
        assert result['arithmetic']=='42' and choice['finish_reason']=='stop'
        idle('survived')
        set_limit(initial)
        retry=ask('retry','alpha',items,200)
        verify(retry)
        assert retry==baseline
        result['item']=retry['data'][0]['id']
        idle('complete')
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(status='PASS',no_kernel_pressure=True)
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
