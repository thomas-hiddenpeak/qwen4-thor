"""Discard successful writes then use a second SDK process for lookup only."""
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
    assert out.parent.name=="after"
    result.update(mode=out.parent.name,sdk={},wire={})
    def request(name,path,raw=None,retry=None,tenant='alpha',stored=None,method=None):
        assert len(result['requests'])<56 and name not in result['wire']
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
        def exchange(label,i,case,row):
            op=case['name']
            key=label+'-'+op
            assert row['path']==routes[op] and row['method']=='POST' and row['retry']=='0'
            field='items' if op=='append' else 'metadata'
            body={field:case[field]}
            lookup=case.get('lookup',False)
            if lookup:body['q4t_replay_only']=True
            assert json.loads(row['body'])==body
            r=request(key+('-lookup' if lookup else '-0'),row['path'],row['body'],row['retry'],stored=row['key'])
            assert r['status']==200,(key,r['status'],r['body'][:210])
            if not lookup:return dict(lost=True)
            assert json.loads(r['body'])==json.loads(result['wire'][key+'-0']),key
            return r
        for label in cfg['sdks']:
            suite=cases(label,hid,cid)
            first=perform(cfg,label,suite,exchange)
            result['sdk'][label]=dict(first=first)
            assert len(first['calls'])==len(suite)
            assert first['outcomes']==[dict(lost=True)]*len(suite)
            for task in suite:
                op=task['name']
                if op in ('chat','conversation'):
                    rival=ask(label+'-'+op+'-competing',routes[op],dict(metadata=dict(writer='later-'+label)))
                    assert rival['metadata']==dict(writer='later-'+label)
            again=perform(cfg,label,[dict(t,lookup=True) for t in suite],exchange)
            result['sdk'][label]['restarted']=again
            assert len(again['calls'])==len(suite)
            for task,final in zip(suite,again['outcomes'],strict=True):
                op=task['name']
                payload=json.loads(result['wire'][label+'-'+op+'-0'])
                item=payload['data'][0] if op=='append' else payload
                assert final==dict(status=200,id=item['id'])
                if op in ('chat','conversation'):
                    seen=ask(label+'-'+op+'-read',routes[op])
                    assert seen['metadata']==dict(writer='later-'+label)
                if op=='create':assert ask(label+'-create-saved',root+'/'+item['id'])==payload
            record()
        items=ask('items',routes['append']+'?order=asc&limit=20')
        assert len(items['data'])==4 and not items['has_more']
        appended=[json.loads(result['wire'][k+'-append-0'])['data'][0]
                  for k in cfg['sdks'] if k+'-append-0' in result['wire']]
        assert items['data'][1:]==appended and len({a['id'] for a in appended})==3
        watch('loaded')
        task='python-2.8.1-create'
        created=json.loads(result['wire'][task+'-0'])
        meta=dict(metadata=created['metadata'])
        lookup=dict(meta,q4t_replay_only=True)
        def conflict(name,path,body,key,code,tenant='alpha'):
            obj=ask(name,path,body,status=409,retry='0',stored=key,tenant=tenant)
            assert obj['error']['code']==code,(name,obj)
            assert result['requests'][-1]['headers']['x-should-retry']=='false'
        conflict('other-owner',root,lookup,'write-'+task,'stored_write_outcome_unknown','beta')
        new=ask('independent',root,meta,tenant='beta',stored='write-'+task)
        assert new['id']!=created['id']
        assert ask('independent-lookup',root,lookup,tenant='beta',stored='write-'+task)==new
        conflict('changed',root,dict(metadata=initial_meta,q4t_replay_only=True),'write-'+task,'idempotency_key_conflict')
        conflict('route',routes['conversation'],lookup,'write-'+task,'idempotency_key_conflict')
        conflict('unknown',root,lookup,'fresh','stored_write_outcome_unknown')
        conflict('unplanned',root,dict(items=[dict(type='compaction_trigger')],q4t_replay_only=True),
                 'never-compact','stored_write_outcome_unknown')
        ask('stripped',root,lookup,status=400)
        ask('invalid',routes['append'],dict(items=[],q4t_replay_only=False),stored='never-append',status=400)
        ask('removed',root+'/'+created['id'],method='DELETE')
        conflict('gone',root,lookup,'write-'+task,'stored_result_unavailable')
        assert items==ask('items-final',routes['append']+'?order=asc&limit=20')
        caps=ask('capabilities','/v1/capabilities')['application_state']['stored_write_receipts']
        assert caps['header']=='Idempotency-Key' and caps['lookup_field']=='q4t_replay_only'
        assert caps['lookup_value'] is True and caps['retention_seconds']==86400
        assert len(caps['post_paths'])==4 and caps['missing_receipt']=='stored_write_outcome_unknown'
        generate('online','beta','What is 21 + 22? Reply with just the number.',store=False)
        watch('complete')
        assert counters()==events and memory('high')==initial
        assert result['answers']==dict(chat='1 2 3 4 5 6',online='43')
        result['status']='PASS'
    finally:
        record()
    return result
