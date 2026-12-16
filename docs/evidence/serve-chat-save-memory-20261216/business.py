"""Exercise initial Chat save admission and release on a single private instance."""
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
                 prompt=metric('prompt_tokens_total'),generated=metric('generation_tokens_total'),started=metric('structured_workers_started_total'),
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
    result.update(mode=out.parent.name,wire={})
    def request(name,path,raw=None,retry=None,tenant='alpha',stored=None,method=None):
        assert len(result['requests'])<18 and name not in result['wire']
        method=method or ('GET' if raw is None else 'POST')
        headers={'authorization':'Bearer '+keys[tenant], 'content-type':'application/json'}
        if stored is not None:
            headers['idempotency-key']=stored
        if retry is not None:
            assert retry in ('0','1','2')
            headers['x-stainless-retry-count']=retry
        time.sleep(.055)
        with closing(HTTPSConnection('127.0.0.1',port,timeout=50,context=context)) as c:
            c.request(method,path,raw.encode() if raw is not None else None,headers)
            resp=c.getresponse()
            data=resp.read(1<<20).decode()
            h={k.lower():v for k,v in resp.getheaders() if k.lower() in
               ('content-type','x-should-retry','retry-after','x-request-id')}
            event=dict(name=name,path=path,method=method,tenant=tenant,retry=retry,
                       status=resp.status,headers=h,body=raw,stored=stored)
            result['requests'].append(event)
            result['wire'][name]=data
            record()
            return dict(status=resp.status,headers=h,body=data)
    def ask(name,path,body=None,status=200,**kw):
        r=request(name,path,json.dumps(body) if body is not None else None,**kw)
        assert r['status']==status,(name,r['status'],r['body'][:200])
        return json.loads(r['body'])
    def generate(label,tenant,question,**kwargs):
        r=ask(label,'/v1/chat/completions',dict(model=model,messages=[dict(role='user',content=question)],
              temperature=0,seed=42,max_tokens=32,stream=False,chat_template_kwargs=dict(enable_thinking=False),
              **kwargs),tenant=tenant)
        assert r['choices'][0]['finish_reason']=='stop'
        result.setdefault('answers',{})[label]=r['choices'][0]['message']['content'].strip()
        return r
    try:
        first=watch('baseline')
        path='/v1/chat/completions'
        assert not first['body'] and first['optional']>=2048*MIB
        question='What is 6 times 7? Reply with just the number.'
        generate('warm','alpha',question,store=True)
        parts=[dict(type='text',text=' ')]*250+[dict(type='text',text=question)]
        base=dict(model=model,messages=[dict(role='user',content=parts)],temperature=0,seed=42,
                  max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),store=True)
        payloads={tag:dict(base,request_id='save-guard-'+tag,cancel_token='a'*64,
                           stream=(tag=='sse')) for tag in ('json','sse')}
        assert all(len(json.dumps(obj))<65536 for obj in payloads.values())
        watch('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        for tag,body in payloads.items():
            obj=ask(tag+'-denied',path,body,status=503)
            assert obj['error']['code']=='chat_save_memory_exhausted',obj['error']
            assert not set(obj).intersection({'commit_unknown','choices','id'})
            assert result['requests'][-1]['headers']['content-type'].startswith('application/json')
            ask(tag+'-absent',path+'/'+body['request_id'],status=404)
        denied=watch('denied')
        assert all(low[k]==denied[k] for k in ('prompt','generated','optional')) and not denied['body']
        tiny=generate('online','beta','What is 21 + 22? Reply with just the number.',store=True)
        assert ask('small',path+'/'+tiny['id'],tenant='beta')['choices']==tiny['choices']
        ordinary=ask('ordinary',path,dict(base,store=False,stream=False))
        result['answers']['ordinary']=ordinary['choices'][0]['message']['content'].strip()
        assert ordinary['choices'][0]['finish_reason']=='stop'
        assert watch('continued')['optional']==first['optional']
        set_limit(initial)
        saved=ask('json-recovered',path,payloads['json'])
        assert saved['id']==payloads['json']['request_id'] and saved['choices'][0]['finish_reason']=='stop'
        result['answers']['json']=saved['choices'][0]['message']['content'].strip()
        sse=request('sse-recovered',path,json.dumps(payloads['sse']))
        assert sse['status']==200 and sse['headers']['content-type'].startswith('text/event-stream')
        data=[s[6:] for s in sse['body'].splitlines() if s.startswith('data: ')]
        assert data[-1]=='[DONE]' and data.count('[DONE]')==1
        chunks=[json.loads(s) for s in data[:-1]]
        assert chunks and all('error' not in c and c['id']==payloads['sse']['request_id'] for c in chunks)
        choices=[item for c in chunks for item in c['choices']]
        assert [c['finish_reason'] for c in choices if c.get('finish_reason')]==['stop']
        result['answers']['sse']=''.join(c['delta'].get('content') or '' for c in choices).strip()
        for tag,body in payloads.items():
            route=path+'/'+body['request_id']
            detail=ask(tag+'-detail',route)
            assert detail['id']==body['request_id']
            assert detail['choices'][0]['message']['content'].strip()==result['answers'][tag]
            history=ask(tag+'-messages',route+'/messages')
            assert not history['has_more'] and history['data'][0]['content_parts']==parts
        ask('foreign',route,tenant='beta',status=404)
        duplicate=ask('duplicate',path,payloads['json'],status=409)
        assert duplicate['error']['code']=='object_revision_conflict'
        done=watch('complete')
        assert counters()==events and not done['body'] and done['optional']==first['optional']
        assert result['answers']==dict(warm='42',online='43',ordinary='42',json='42',sse='42')
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
