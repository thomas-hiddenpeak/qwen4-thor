"""Bounded follow-up for route-aware headers behind a configured TLS prefix."""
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
        assert len(result['requests'])<44
        if name!='missing-prefix': path='/service'+path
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
            if not lose:return raw if name in ('original-content','merged-content') else json.loads(raw)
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
    import hashlib
    files,uploads='/v1/files','/v1/uploads'
    lookup='?q4t_replay_only=true'
    unknown,conflict='stored_write_outcome_unknown','idempotency_key_conflict'
    first=watch('baseline')
    ask('missing-prefix','alpha',files,400)
    cap=ask('capabilities','alpha','/v1/capabilities',200)
    for name in ('files','uploads'):
        receipt=cap[name]['creation_receipt']
        assert receipt['lookup_query']==lookup[1:] and receipt['retention_seconds']==86400
        assert receipt['header']=='Idempotency-Key' and receipt['missing_receipt']==unknown
    assert cap['uploads']['creation_receipt']['operations']==['create','parts']
    def post(name,path,key,data,*,who='alpha',retry=None,error=None,lose=False):
        if isinstance(data,bytes):
            boundary='test-'+name
            start=('--'+boundary+'\r\nContent-Disposition: form-data; name="').encode()
            if path.startswith(files):
                form=start+b'purpose"\r\n\r\nuser_data\r\n'+start+b'file"; filename="answer.txt"\r\nContent-Type: text/plain'
            else:
                form=start+b'data"; filename="row"'
            data=form+b'\r\n\r\n'+data+('\r\n--'+boundary+'--\r\n').encode()
            media='multipart/form-data; boundary='+boundary
        else:media='application/json'
        value=ask(name,who,path,409 if error else 200,data,key=key,retry=retry,lose=lose,media=media)
        if error:assert value['error']['code']==error,(name,value)
        return value
    def exercise(name,path,data,other):
        post(name+'-no-key',path,None,data,retry=1,error=unknown)
        post(name+'-unknown',path,name,data,retry=1,error=unknown)
        post(name+'-create',path,name,data,lose=True)
        value=post(name+'-lookup',path+lookup,name,data)
        assert post(name+'-retry',path,name,data,retry=1)==value
        post(name+'-changed',path,name,other,error=conflict)
        post(name+'-foreign',path+lookup,name,data,who='beta',error=unknown)
        return value
    raw=b'four\x00two\n'
    original=exercise('file',files,raw,raw[:-1]+b'x')
    assert original['bytes']==len(raw) and original['filename']=='answer.txt'
    target=files+'/'+original['id']
    assert ask('original-content','alpha',target+'/content',200)==raw
    assert ask('original-list','alpha',files,200)['data']==[original]
    assert ask('remove','alpha',target,200,delete=True)['deleted']
    post('deleted',files+lookup,'file',raw,error='stored_result_unavailable')
    assert not ask('empty','alpha',files,200)['data']
    endpoint='/v1/chat/completions'
    question=dict(model=model,messages=[dict(role='user',content='What is 17 + 25? Reply with just the number.')],
                  temperature=0,seed=42,max_tokens=32,chat_template_kwargs=dict(enable_thinking=False),stream=False)
    row=dict(custom_id='check-42',method='POST',url=endpoint,body=question)
    line=json.dumps(row,separators=(',',':')).encode()+b'\n'
    spec=dict(bytes=len(line),filename='input.jsonl',purpose='batch',mime_type='application/jsonl')
    upload=exercise('upload',uploads,spec,dict(spec,filename='second.jsonl'))
    assert upload['status']=='pending'
    path=uploads+'/'+upload['id']
    parts=path+'/parts'
    part=exercise('part',parts,line,line.replace(b'25?',b'26?'))
    assert part['upload_id']==upload['id']
    options=dict(part_ids=[part['id']],md5=hashlib.md5(line,usedforsecurity=False).hexdigest())
    finished=post('finish',path+'/complete',None,options)
    assert finished['status']=='completed' and finished['id']==upload['id']
    assert post('finish-again',path+'/complete',None,options)==finished
    assert post('current',uploads,'upload',dict(spec,q4t_replay_only=True))==finished
    post('closed',parts+lookup,'part',line,error='upload_not_pending')
    source=finished['file']
    assert ask('merged-content','alpha',files+'/'+source['id']+'/content',200)==line
    assert ask('merged-list','alpha',files,200)['data']==[source]
    assert not ask('other-list','beta',files,200)['data']
    before=idle('reconciled')
    assert before['generated']==first['generated'] and before['charged']==first['charged']
    root='/v1/batches'
    data=dict(input_file_id=source['id'],endpoint=endpoint,completion_window='24h')
    batch=post('batch',root,'job',data)
    target=root+'/'+batch['id']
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
    online=ask('chat','beta',endpoint,200,question)
    other=online['choices'][0]['message']['content'].strip()
    last=idle('complete')
    result['answers']=dict(batch=value,chat=other)
    assert value==other=='42'
    assert last['charged']==completed['charged'] and counters()==events
    assert last['online']-first['online']==online['usage']['total_tokens']>0
    result['status']='PASS'
    record()
    return result
