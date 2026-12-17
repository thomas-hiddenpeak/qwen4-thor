"""Real Batch output graded through a separate Evals upload and private TLS clients."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
import time

MIB=1024**2



def run(port,ca,keys,model,out,get,proc,ingress,leaf):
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
            m=re.search(rb'^q4t_'+re.escape(key.encode())+rb' ([0-9.eE+-]+)$',buf,re.M)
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
        row['batches']=json.loads(cfg)['batches']
        row['charged']=metric('client_batch_rate_settled_tokens_total{client="alpha"}')
        row['reserved']=metric('client_batch_rate_reserved_tokens{client="alpha"}')
        row['online']=metric('client_rate_settled_tokens_total{client="beta"}')
        row['jobs']=json.loads(cfg)['responses_background']
        row['objects']=json.loads(cfg)['application_state_health']
        result['observations'].append(row)
        record()
        return row
    initial=memory('high')
    assert initial==20480*MIB
    events=counters()
    result['requests']=[]
    def ask(name,tenant,path,expected,data=None,*,key=None,retry=None,lose=False,delete=False,media='application/json'):
        assert len(result['requests'])<30
        body=None
        headers={'Authorization':'Bearer '+keys[tenant]}
        if key:headers['Idempotency-Key']=key
        if retry:headers['X-Stainless-Retry-Count']=str(retry)
        if data is not None:
            body=data if isinstance(data,bytes) else json.dumps(data,separators=(',',':')).encode()
            assert len(body)<65536
            headers['Content-Type']=media
            (out/(name+'.request')).write_bytes(body)
        method='DELETE' if delete else 'GET' if body is None else 'POST'
        with closing(HTTPSConnection('127.0.0.1',port,timeout=65,context=context)) as conn:
            conn.request(method,path,body,headers)
            reply=conn.getresponse()
            raw=b'' if lose else reply.read(1<<20)
            reply.close()
            (out/(name+'.wire')).write_bytes(raw)
            result['requests'].append(dict(name=name,tenant=tenant,method=method,path=path,
                status=reply.status,bytes=len(body or b''),test_key=key,retry=retry,
                body_consumed=not lose,should_retry=reply.getheader('X-Should-Retry')))
            record()
            assert reply.status==expected,(name,reply.status,raw[:250])
            if expected==409:assert reply.getheader('X-Should-Retry')=='false'
            if not lose:return json.loads(raw)
    def idle(label):
        for i in range(70):
            r=watch(label if not i else label+'-wait')
            jobs=r['jobs']
            if not (r['batches']['owned'] or r['batches']['reserved_result_bytes'] or r['reserved'] or
                    jobs['owned'] or r['body'] or r['active'] or jobs['input_bytes'] or
                    jobs['input_reserved_bytes'] or r['optional']!=first['optional']):
                return r
            time.sleep(.08)
        raise AssertionError(r)
    root='/v1/batches'
    first=watch('baseline')
    capabilities=ask('capabilities','alpha','/v1/capabilities',200)
    info=capabilities['batches']['creation_receipt']
    assert info['lookup_field']=='q4t_replay_only' and info['retention_seconds']==86400
    def lookup(data):return dict(data,q4t_replay_only=True)
    def denial(name,path,data,key,code,who='alpha',retry=None):
        error=ask(name,who,path,409,data,key=key,retry=retry)['error']
        assert error['code']==code,error
    def upload(purpose,row):
        line=json.dumps(row,separators=(',',':'))+'\n'
        data=('--b\r\nContent-Disposition: form-data; name="purpose"\r\n\r\n'+purpose+
              '\r\n--b\r\nContent-Disposition: form-data; name="file"; filename="input.jsonl"'
              '\r\n\r\n'+line+'\r\n--b--\r\n')
        file=ask('upload-'+purpose,'alpha','/v1/files',200,data.encode(),
                 media='multipart/form-data; boundary=b')
        assert file['purpose']==purpose and file['bytes']==len(line.encode())
        return file['id']
    prompt='What is 17 + 25? Reply with just the number.'
    endpoint='/v1/chat/completions'
    question=dict(model=model,messages=[dict(role='user',content=prompt)],temperature=0,seed=42,
                  max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    file=upload('batch',dict(custom_id='check-42',method='POST',url=endpoint,body=question))
    data=dict(input_file_id=file,endpoint=endpoint,completion_window='24h',metadata={'scope':'original'})
    unknown='stored_write_outcome_unknown'
    denial('no-receipt',root,lookup(data),'job',unknown)
    ask('missing-key','alpha',root,400,lookup(data))
    denial('no-key-retry',root,data,None,unknown,retry=1)
    denial('new-key-retry',root,data,'other',unknown,retry=1)
    ask('create','alpha',root,200,data,key='job',lose=True)
    receipt=ask('lookup','alpha',root,200,lookup(data),key='job')
    assert receipt['object']=='batch' and receipt['input_file_id']==file
    target=root+'/'+receipt['id']
    denial('foreign-lookup',root,lookup(data),'job',unknown,'beta')
    denial('changed',root,dict(data,metadata={'scope':'different'}),'job','idempotency_key_conflict')
    ask('foreign','beta',target,404)
    assert ask('remove-source','alpha','/v1/files/'+file,200,delete=True)['deleted']
    for i in range(4):
        time.sleep(.6*2**i)
        done=ask('poll'+str(i),'alpha',target,200)
        if done['status'] in ('completed','failed','cancelled','expired'):break
    assert done['status']=='completed' and done['request_counts']==dict(total=1,completed=1,failed=0),done
    output=ask('output','alpha','/v1/files/'+done['output_file_id']+'/content',200)
    assert output['custom_id']=='check-42' and output['response']['status_code']==200
    answer=output['response']['body']
    value=answer['choices'][0]['message']['content'].strip()
    completed=idle('completed')
    assert done['usage']['total_tokens']==answer['usage']['total_tokens']==completed['charged']-first['charged']>0
    assert ask('retry','alpha',root,200,data,key='job',retry=1)==done
    assert ask('final','alpha',root,200,lookup(data),key='job')==done
    assert ask('list','alpha',root,200)['data']==[done]
    replayed=idle('replayed')
    source=upload('evals',dict(item=dict(count=42),sample=dict(output_text=value)))
    definition=dict(name='Check Batch output',data_source_config=dict(type='custom',
          item_schema=dict(type='object',properties=dict(count=dict(type='integer')),required=['count']),
          include_sample_schema=True),testing_criteria=[dict(name='Check',type='string_check',
          input='{{sample.output_text}}',operation='eq',reference='{{item.count}}')])
    parent=ask('definition','alpha','/v1/evals',201,definition)
    collection='/v1/evals/'+parent['id']+'/runs'
    body=dict(data_source=dict(type='jsonl',source=dict(type='file_id',id=source)))
    ask('evaluate','alpha',collection,201,body,key='evaluate',lose=True)
    assert ask('remove-eval','alpha','/v1/files/'+source,200,delete=True)['deleted']
    for i in range(3):
        time.sleep(.3*2**i)
        run=ask('graded'+str(i),'alpha',collection,200,lookup(body),key='evaluate')
        if run['status'] not in ('queued','in_progress'):break
    assert run['status']=='completed' and run['result_counts']==dict(total=1,passed=1,failed=0,errored=0),run
    page=ask('items','alpha',collection+'/'+run['id']+'/output_items',200)
    assert len(page['data'])==1 and page['data'][0]['status']=='pass'
    graded=idle('graded')
    for metric in ('prompt','generated','charged','online'):
        assert completed[metric]==replayed[metric]==graded[metric]
    online=ask('independent','beta',endpoint,200,question)
    other=online['choices'][0]['message']['content'].strip()
    last=idle('complete')
    result['answers']=dict(batch=value,other=other)
    assert value==other=='42' and last['charged']==completed['charged']
    assert last['online']-first['online']==online['usage']['total_tokens']>0 and counters()==events
    result['status']='PASS'
    record()
    return result
