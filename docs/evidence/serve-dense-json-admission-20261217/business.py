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
    path='/v1/chat/completions'
    def post(name,tenant,payload,expected,key=None,chunked=False):
        assert len(result['requests'])<8 and len(payload)<=65536
        (out/(name+'.json')).write_bytes(payload)
        headers={'Authorization':'Bearer '+keys[tenant],'Content-Type':'application/json'}
        if key:headers['Idempotency-Key']=key
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            wire=[payload[:3049],payload[3049:]] if chunked else payload
            conn.request('POST',path,wire,headers,encode_chunked=chunked)
            reply=conn.getresponse()
            raw=reply.read(1<<20)
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,status=reply.status,chunked=chunked,
                                           key=key,bytes=len(payload)))
            record()
            assert reply.status==expected,(name,reply.status,raw[:220])
            value=json.loads(raw)
            if expected==200:
                assert value['choices'][0]['finish_reason']=='stop'
                result.setdefault('answers',{})[name]=value['choices'][0]['message']['content'].strip()
            elif expected==503:
                assert value['error']['code']=='body_capacity_exhausted' and value['error']['param']=='body'
            elif expected==409:
                assert value['error']['code']=='stored_write_outcome_unknown'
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
    def same(a,b):
        for k in ['prompt','generated','optional','body','events']:
            assert a[k]==b[k],(k,a[k],b[k])
    def encode(body):
        return json.dumps(body,separators=(',',':')).encode()
    question='What is 17 + 25? Reply with just the number.'
    parts=[dict(type='text',text=' ')]*2000+[dict(type='text',text=question)]
    opts=dict(model=model,messages=[dict(role='user',content=parts)],store=True,
              temperature=0,seed=42,max_tokens=32,
              chat_template_kwargs=dict(enable_thinking=False),stream=False)
    request=encode(opts)
    lookup=encode(dict(opts,q4t_replay_only=True))
    ordinary=encode(dict(opts,messages=[dict(role='user',content=question)],store=False)).ljust(65536)
    assert 50000<len(request)<len(lookup)<len(ordinary)==65536
    try:
        first=watch('baseline')
        assert first['body']==0 and first['optional']>=2048*MIB
        original=post('create','alpha',request,200,'dense-first')
        created=idle('saved')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        post('denied-lookup','alpha',lookup,503,'dense-first')
        post('denied-create','alpha',request,503,'dense-second',True)
        refused=idle('guarded')
        same(created,refused)
        post('online','beta',ordinary,200)
        survivor=idle('survived')
        set_limit(initial)
        recovered=post('replay','alpha',lookup,200,'dense-first')
        assert recovered['id']==original['id'] and recovered['choices']==original['choices']
        post('unclaimed','alpha',lookup,409,'dense-second')
        checked=idle('checked')
        same(checked,survivor)
        new=post('retry','alpha',request,200,'dense-second',True)
        assert new['id']!=original['id']
        last=idle('complete')
        assert last['generated']>survivor['generated']>created['generated']>first['generated']
        assert len(result['requests'])==7
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']=={n:'42' for n in ['create','online','replay','retry']},result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
