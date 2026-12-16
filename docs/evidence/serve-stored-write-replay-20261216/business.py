"""Drop replies after the authenticated TLS round trip, then verify durable state."""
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
    from cases import cases
    from driver import perform
    cfg=json.loads(Path(__file__).with_name('paths.json').read_bytes())
    fixed=out.parent.name=='after'
    result.update(mode=out.parent.name,sdk={},pressure={},wire={})
    def request(name,path,raw=None,retry=None,tenant='alpha'):
        assert len(result['requests'])<62 and name not in result['wire']
        method='GET' if raw is None else 'POST'
        headers={'authorization':'Bearer '+keys[tenant], 'content-type':'application/json'}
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
                       status=resp.status,headers=h,body=raw)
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
        assert not first['body'] and first['optional']>=2048*MIB
        initial_meta=dict(writer='initial')
        original=generate('chat','alpha',
            'Repeat the following line verbatim without commentary or punctuation.\n1 2 3 4 5 6',
            store=True,logprobs=True,top_logprobs=20,metadata=initial_meta)
        root='/v1/conversations'
        conv=ask('conversation',root,dict(metadata=initial_meta,items=[
                 dict(role='user',content=[dict(type='input_text',text='x ')]*175)]))
        cid=conv['id']
        hid=original['id']
        routes=dict(chat='/v1/chat/completions/'+hid,conversation=root+'/'+cid,
                    create=root,append=root+'/'+cid+'/items',read=root+'/'+cid)
        def submit(label, case, row, name):
            op=case['name']
            assert row['path']==routes[op] and row['method']==('GET' if op=='read' else 'POST')
            if op!='read':
                field='items' if op=='append' else 'metadata'
                assert json.loads(row['body'])=={field:case[field]}
            return request(name,row['path'],row['body'] or None,row['retry'])
        def drop(label,i,case,row):
            op=case['name']
            key=label+'-'+op
            attempt=int(row['retry'])
            assert attempt<2
            r=submit(label,case,row,key+'-'+str(attempt))
            if not attempt:
                assert r['status']==200,(key,r['status'],r['body'][:210])
                if op in ('chat','conversation'):
                    rival=ask(key+'-competing',routes[op],dict(metadata=dict(writer='later-'+label)))
                    assert rival['metadata']==dict(writer='later-'+label)
                if op=='create':
                    obj=json.loads(r['body'])
                    assert ask(key+'-saved',root+'/'+obj['id'])==obj
                return dict(lost=True)
            if op in ('chat','conversation'):
                seen=ask(key+'-read',routes[op])
                assert seen['metadata']==dict(writer=('later-' if fixed else '')+label)
            if fixed and op!='read':
                assert r['status']==409 and r['headers'].get('x-should-retry')=='false',r['body'][:240]
                assert json.loads(r['body'])['error']['code']=='stored_write_outcome_unknown'
            else:
                assert r['status']==200
                if op=='create':
                    assert json.loads(r['body'])['id']!=json.loads(result['wire'][key+'-0'])['id']
            return r
        for label in cfg['sdks']:
            suite=cases(label,hid,cid)
            obs=perform(cfg,label,suite,drop)
            result['sdk'][label]=obs
            assert len(obs['calls'])==len(suite)*2
            assert [x['status'] for x in obs['outcomes']]==[409 if fixed and c['name']!='read' else 200 for c in suite]
            record()
        items=ask('items',routes['append']+'?order=asc&limit=20')
        assert len(items['data'])==(4 if fixed else 7)
        for op in ('chat','conversation','append'):
            payload=dict(items=[dict(role='user',content='denied')]) if op=='append' else dict(metadata=initial_meta)
            ask(op+'-foreign',routes[op],payload,status=404,retry='1',tenant='beta')
        watch('loaded')
        set_limit((memory('current')+1200*MIB+4095)&~4095)
        low=watch('limited')
        assert 550*MIB<low['headroom']<low['optional']
        def refuse(label,i,case,row):
            r=submit(label,case,row,'pressure-'+case['name']+'-'+row['retry'])
            assert r['status']==503 and json.loads(r['body'])['error']['code']=='stored_metadata_memory_exhausted'
            assert (r['headers'].get('x-should-retry')=='false')==fixed
            return r
        for label,op in [('python-3.55.1','chat'),('node-7.47.0','conversation')]:
            suite=[dict(name=op,id=hid if op=='chat' else cid,metadata=dict(writer='after'))]
            obs=perform(cfg,label,suite,refuse)
            result['pressure'][label]=obs
            assert len(obs['calls'])==(1 if fixed else 3)
            assert obs['outcomes']==[dict(status=503,code='stored_metadata_memory_exhausted')]
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        watch('continued')
        set_limit(initial)
        for op in ('chat','conversation'):
            seen=ask(op+'-unchanged',routes[op])
            label='node-6.34.0' if op=='chat' else 'node-7.47.0'
            assert seen['metadata']==dict(writer=('later-' if fixed else '')+label)
            approved=ask(op+'-manual',routes[op],dict(metadata=dict(writer='approved')),retry='0')
            assert approved==dict(seen,metadata=dict(writer='approved'))
            assert ask(op+'-persisted',routes[op])==approved
        assert items==ask('items-final',routes['append']+'?order=asc&limit=20')
        watch('complete')
        assert counters()==events
        assert result['answers']==dict(chat='1 2 3 4 5 6',online='43')
        result['status']='PASS'
    finally:
        if memory('high')!=initial:set_limit(initial)
        record()
    return result
