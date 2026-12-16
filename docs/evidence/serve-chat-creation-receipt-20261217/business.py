"""Exercise SDK retries after lost Chat acknowledgements on a single private instance."""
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
        assert len(result['requests'])<30 and name not in result['wire']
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
    from bridge import exchange
    result.update(answers={},sdk={},ids={})
    def idle(label):
        for i in range(36):
            row=watch(label)
            jobs=row['jobs']
            if (not any(jobs[k] for k in ('owned','queued','running','uncertain','input_bytes','input_reserved_bytes'))
                    and not row['body'] and row['optional']==first['optional']):
                return row
            time.sleep(.1)
        raise AssertionError(row)
    def unchanged(a,b):
        assert all(a[k]==b[k] for k in ('prompt','generated','optional','events','body')) and not b['body']
    def denied(r, code='stored_write_outcome_unknown'):
        assert r['status']==409 and r['headers']['x-should-retry']=='false' and 'retry-after' not in r['headers']
        assert r['headers']['content-type'].startswith('application/json')
        obj=json.loads(r['body'])
        assert obj['error']['code']==code
        assert set(obj)=={'error'}
    import io
    from tools.examples import chat_client
    from tools.examples.response_project_receipt import _read_revision
    def decoded(raw,stream):
        reader=chat_client.read_sse if stream else chat_client.read_json
        return reader(io.BytesIO(raw.encode()))
    def project_input():
        fn=dict(name='read_release_record',strict=True,description='Read the device publication revision.',
                parameters=dict(type='object',properties={},required=[],additionalProperties=False))
        return dict(base,stream=True,max_tokens=128,stream_options=options,
            messages=[dict(role='system',content='Call read_release_record with {} to obtain the real revision.'),
                      dict(role='user',content='Please look up the actual device publication revision now.')],
            tools=[dict(type='function',function=fn)],tool_choice=dict(type='function',function=dict(name=fn['name'])),
            parallel_tool_calls=False)
    try:
        first=watch('baseline')
        path='/v1/chat/completions'
        caps=ask('capabilities','/v1/capabilities')['application_state']
        receipt=caps['stored_chat_creation_receipt']
        assert receipt['requires_store'] and receipt['lookup_field']=='q4t_replay_only' and receipt['retention_seconds']==86400
        assert caps['stored_chat_creation_retry']['idempotency_key']
        question='What is 6 times 7? Reply with just the number.'
        base=dict(model=model,messages=[dict(role='user',content=question)],temperature=0,seed=42,
                  max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),store=True,stream=False)
        options=dict(include_usage=True,include_obfuscation=False)
        prior=first
        for label,sdk,body in [('json','python-3.55.1',base),
                              ('sse','node-7.47.0',dict(base,stream=True,stream_options=options))]:
            seen={}
            def forward(index,raw,route,key):
                name=label+'-'+index
                assert route==path
                reply=request(name,route,raw,index,stored=key)
                assert reply['status']==200,(name,reply['status'],reply['body'][:250])
                result_value=decoded(reply['body'],body['stream'])
                assert result_value.message['content'].strip()=='42' and result_value.finish_reason=='stop'
                if index=='0':
                    seen.update(value=result_value,obs=idle(name))
                    assert seen['obs']['generated']>prior['generated']
                else:
                    assert result_value==seen['value'],(result_value,seen['value'])
                    unchanged(seen['obs'],idle(name))
                return reply
            result['sdk'][label]=exchange(sdk,body,forward)
            identifier=seen['value'].id
            result['ids'][label]=identifier
            result['answers'][label]=seen['value'].message['content'].strip()
            assert result['sdk'][label]['id']==identifier
            saved=ask(label+'-detail',path+'/'+identifier)
            assert saved['id']==identifier and saved['choices'][0]['message']==seen['value'].message
            replay=request(label+'-explicit',path,json.dumps(dict(body,q4t_replay_only=True)),stored='receipt-'+sdk.split('-')[0])
            assert replay['status']==200 and decoded(replay['body'],body['stream'])==seen['value']
            unchanged(seen['obs'],idle(label+'-read'))
            prior=seen['obs']
        assert len(set(result['ids'].values()))==2
        query=dict(base,q4t_replay_only=True)
        key='receipt-python'
        denied(request('foreign-query',path,json.dumps(query),stored=key,tenant='beta'))
        ask('foreign',path+'/'+result['ids']['json'],status=404,tenant='beta')
        denied(request('missing',path,json.dumps(query),stored='absent'))
        denied(request('retry-missing',path,json.dumps(base),'1',stored='absent'))
        denied(request('unkeyed',path,json.dumps(base),'2'),'stored_chat_outcome_unknown')
        denied(request('different',path,json.dumps(dict(base,seed=43)),stored=key),'idempotency_key_conflict')
        denied(request('different-target','/v1/conversations','{}',stored=key),'idempotency_key_conflict')
        for name,body,k in [('no-key',query,None),('no-store',dict(base,store=False),key),
                            ('bad-flag',dict(base,q4t_replay_only=False),key)]:
            err=ask(name,path,body,stored=k,status=400)
            assert err['error']['param']==('store' if name=='no-store' else 'q4t_replay_only'),err
        detail=path+'/'+result['ids']['json']
        ask('metadata',detail,dict(metadata=dict(record='revised')))
        changed=ask('same-post',path,base,stored=key)
        assert changed['id']==result['ids']['json'] and changed['metadata']==dict(record='revised')
        assert ask('erase',detail,method='DELETE')['deleted']
        denied(request('deleted',path,json.dumps(query),stored=key))
        unchanged(prior,idle('restrictions'))
        # Model/tool execution must not repeat when either stored turn is recovered.
        call=project_input()
        original=request('tool-first',path,json.dumps(call),stored='project-call')
        assert original['status']==200,original['body'][:320]
        committed=idle('tool-first')
        assert committed['generated']>prior['generated']
        again=request('tool-lookup',path,json.dumps(dict(call,q4t_replay_only=True)),stored='project-call')
        assert again['status']==200
        recovered=decoded(again['body'],True)
        assert recovered==decoded(original['body'],True)
        unchanged(committed,idle('tool-recovered'))
        assert recovered.finish_reason=='tool_calls' and len(recovered.message['tool_calls'])==1
        tool=recovered.message['tool_calls'][0]
        assert tool['type']=='function' and tool['function']['name']=='read_release_record'
        assert json.loads(tool['function']['arguments'])=={}
        result['ids']['tool']=recovered.id
        source=_read_revision(dict(record='docs/evidence/serve-storage-guard-release-20261216/issued.json',
            sha256='be7e45cd3dbf0e3a4283d247138621eb343b0a192fb09efd8738a904c7b11fc0'))
        result['reads']=[dict(call_id=tool['id'],source=source)]
        revision=source['publication_revision']
        follow=dict(call,stream=False,tool_choice='none',
            messages=call['messages']+[recovered.message,dict(role='tool',tool_call_id=tool['id'],
                      content=json.dumps(dict(publication_revision=revision))),
                      dict(role='user',content='Reply with only the numeric publication_revision from the returned tool result.')])
        follow.pop('stream_options')
        original=ask('answer-first',path,follow,stored='project-answer')
        result['ids']['answer']=original['id']
        after_answer=idle('answer-first')
        assert after_answer['generated']>committed['generated']
        restored=ask('answer-lookup',path,dict(follow,q4t_replay_only=True),stored='project-answer')
        assert restored==original
        result['answers']['revision']=restored['choices'][0]['message']['content'].strip()
        assert restored['choices'][0]['finish_reason']=='stop'
        listing=ask('own-list',path)
        assert not listing['has_more'] and len(listing['data'])==3
        assert {r['id'] for r in listing['data']}==set(result['ids'].values())-{result['ids']['json']}
        assert ask('foreign-list',path,tenant='beta')['data']==[]
        done=idle('complete')
        unchanged(after_answer,done)
        assert counters()==events and done['limit']==initial
        assert result['answers']==dict(json='42',sse='42',revision=str(revision))
        result['status']='PASS'
    finally:
        record()
    return result
