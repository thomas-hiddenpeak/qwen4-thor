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
        assert len(result["requests"]) < 20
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
    path='/v1/chat/completions'
    def generate(name,tenant,question,**params):
        req=dict(model=model,messages=[dict(role='user',content=question)],
                 temperature=0,seed=42,max_tokens=32,stream=False,
                 chat_template_kwargs=dict(enable_thinking=False),**params)
        payload=json.dumps(req).encode()
        (out/(name+'.json')).write_bytes(payload)
        response=ask(name,tenant,path,200,payload)
        choice=response['choices'][0]
        result.setdefault('answers',{})[name]=choice['message']['content'].strip()
        record()
        assert choice['finish_reason']=='stop'
        return response
    def post(name, endpoint, request):
        data=json.dumps(request,ensure_ascii=False,separators=(',',':')).encode()
        (out/(name+'.json')).write_bytes(data)
        return ask(name,'alpha',endpoint,200,data)
    def wire(name):
        return (out/(name+'.wire')).read_bytes()
    try:
        first=watch('baseline')
        assert not first['body'] and first['optional']>=2048*MIB
        issued=Path(__file__).resolve().parents[2]/'docs/evidence/serve-storage-guard-release-20261216/issued.json'
        revision=json.loads(issued.read_bytes())['publication']['publication_revision']
        assert revision==792
        history=[dict(role='user',content='The following text is a project release record.'),
                 dict(role='user',content=[dict(type='input_text',text='x ')]*175),
                 dict(role='user',content=f'The registered q4t deployment revision is {revision}.')]
        created=post('create','/v1/conversations',dict(items=history))
        conv=created['id']
        listing='/v1/conversations/'+conv+'/items'
        page_path=listing+'?order=asc&limit=3'
        page=ask('page','alpha',page_path,200)
        assert len(page['data'])==3 and not page['has_more']
        a,b,c=page['data']
        assert len(b['content'])==175 and page['first_id']==a['id'] and page['last_id']==c['id']
        detail=listing+'/'+b['id']
        assert ask('item','alpha',detail,200)==b
        selected=listing+'?limit=1&after='+c['id']
        only=ask('selected','alpha',selected,200)
        assert only['data']==[b] and only['has_more']
        assert all(len(wire(n)) < 65536 for n in ('page','item','selected'))
        idle('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert low['headroom']<low['optional']
        for name,route in [('item_denied',detail),('page_denied',page_path),('selected_denied',selected)]:
            rejected=ask(name,'alpha',route,503)
            assert rejected['error']['code']=='conversation_read_memory_exhausted'
            assert 'data' not in rejected and 'content' not in rejected
        idle('rejected')
        for name,route in [('foreign',detail),('foreign_list',page_path)]:
            assert 'error' in ask(name,'beta',route,404)
        assert 'error' in ask('missing','alpha',listing+'/msg_unknown',404)
        assert 'error' in ask('bad_cursor','alpha',listing+'?after=msg_unknown',400)
        assert ask('small','alpha',listing+'/'+a['id'],200)==a
        tiny=ask('tiny','alpha',listing+'?limit=1',200)
        assert tiny['data']==[c] and tiny['has_more']
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        idle('continued')
        set_limit(initial)
        for name,route in [('page',page_path),('item',detail),('selected',selected)]:
            ask(name+'_retry','alpha',route,200)
            assert wire(name)==wire(name+'_retry')
        idle('recovered')
        response=post('resume','/v1/responses',dict(
            model=model,temperature=0,reasoning=dict(effort='none'),max_output_tokens=32,
            conversation=conv,store=True,input='What is the registered q4t deployment revision in the project record? Reply with the number only.'))
        assert response['status']=='completed' and response['conversation']['id']==conv
        answer=''.join(part['text'] for item in response['output'] if item['type']=='message'
                       for part in item['content'] if part['type']=='output_text').strip()
        result['answers']['resume']=answer
        final=ask('tail','alpha',listing+'?order=asc&after='+c['id'],200)
        assert not final['has_more']
        msgs=[m for m in final['data'] if m.get('type')=='message']
        assert [m['role'] for m in msgs]==['user','assistant']
        assert msgs[-1]['content'][-1]['text'].strip()==answer
        assert ask('saved','alpha','/v1/responses/'+response['id'],200)['output']==response['output']
        idle('complete')
        assert len(result['requests'])==20
        for row in result['observations'][1:]:
            health=row['objects']
            assert health['state']=='ready' and health['workers_started']==1
            assert health['workers_reaped']==health['controller_failures']==health['controller_recoveries']==0
        assert counters()==events
        result.update(no_kernel_pressure=True,status='PROTOCOL_PASS')
        assert result['answers']==dict(online='43',resume=str(revision)),result['answers']
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
