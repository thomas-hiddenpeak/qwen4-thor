"""Private TLS round trip with the real model, two live policy changes and a queued batch."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import base64
import ssl
import time


def run(port, ca, keys, model, out, get, proc, ingress, publish):
    root = Path(__file__).resolve().parents[2]
    result = dict(model_pid=proc.pid, ingress_pid=ingress.pid, requests=[], status='INCOMPLETE',
                  answers={}, counts={})
    context = ssl.create_default_context(cafile=ca)
    api = '/v1/responses'
    counter = api + '/input_tokens'
    def snapshot():
        (out/'business.json').write_text(json.dumps(result, indent=2) + '\n')
    def check():
        assert proc.poll() is None and ingress.poll() is None and get('/readyz')[0] == 200
    def call(name, path, payload=None, status=200, owner='alpha'):
        assert len(result['requests']) < 24
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        method, body = 'GET', None
        if payload is not None:
            method = 'POST'
            headers['Content-Type'] = ('multipart/form-data; boundary=batch' if isinstance(payload,bytes)
                                       else 'application/json')
            body = payload if isinstance(payload,bytes) else json.dumps(payload, separators=(',', ':')).encode()
            (out/(name+'.request')).write_bytes(body)
        with closing(HTTPSConnection('127.0.0.1', port, timeout=64, context=context)) as client:
            start = time.monotonic()
            client.request(method, path, body, headers)
            response = client.getresponse()
            raw = response.read(1 << 20)
            elapsed = time.monotonic() - start
            steps = {k: int(response.getheader('X-Q4T-Preparation-'+k, '0'))
                     for k in ('Model-Steps','Input-Tokens','Output-Tokens')}
        assert len(raw) < (1 << 20) and not any(k.encode() in raw for k in keys.values())
        (out/(name+'.wire')).write_bytes(raw)
        record = dict(name=name, owner=owner, method=method, path=path, preparation=steps,
                      actual=response.status, expected=status, seconds=elapsed,
                      request=hashlib.sha256(body or b'').hexdigest(), reply=hashlib.sha256(raw).hexdigest())
        result['requests'].append(record)
        value = ([json.loads(line) for line in raw.splitlines()] if name in ('output','errors')
                 else json.loads(raw))
        if 'usage' in value:record['usage']=value['usage']
        snapshot()
        print(name,response.status,steps['Model-Steps'],flush=True)
        assert response.status == status, name
        check()
        return value
    def only(response,kind):
        assert response['status']=='completed'
        item,=[item for item in response['output'] if item['type']==kind]
        return item
    def rates(name):
        status,raw=get('/metrics')
        assert status==200
        seen={}
        for kind in ('','batch_'):
            for tag in ('requests','tokens','reserved_tokens','admitted_total','settled_tokens_total'):
                key='q4t_client_'+kind+'rate_'+tag+'{client="alpha"} '
                line,=[k for k in raw.decode().splitlines() if k.startswith(key)]
                seen[kind+tag]=int(line[len(key):])
        result['counts'][name]=seen
        snapshot()
        return seen
    assert not any(rates('start').values())
    result.update(policies=[],waiting=[])
    base=dict(model=model,store=False,reasoning={'effort':'none'},temperature=0,
              input='Return just the integer 42. Do not include any labels, punctuation or explanation.')
    entries={'anchor':dict(base,max_output_tokens=16),'implicit':base,
             'null':dict(base,max_output_tokens=None),'large':dict(base,max_output_tokens=48),
             'small':dict(base,max_output_tokens=16)}
    lines=''.join(json.dumps(dict(custom_id=k,method='POST',url=api,body=v),separators=(',',':'))+'\n'
                  for k,v in entries.items())
    file=('--batch\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch'
          '\r\n--batch\r\nContent-Disposition: form-data; name="file"; filename="history.jsonl"'
          '\r\n\r\n'+lines+'\r\n--batch--\r\n').encode()
    source=call('input','/v1/files',file)
    assert source['bytes']==len(lines.encode()) and source['purpose']=='batch'
    endpoint='/v1/batches'
    queued=call('batch',endpoint,dict(input_file_id=source['id'],endpoint=api,completion_window='24h'))
    target=endpoint+'/'+queued['id']
    call('cross-batch',target,status=404,owner='beta')
    start=time.monotonic()
    for stage,(cap,rpm) in enumerate([(96,2),(24,5)],1):
        for i in range(65):
            assert time.monotonic()-start < 43
            time.sleep(.3)
            status,raw=get('/v1/config')
            assert status==200
            cfg=json.loads(raw)
            waiting=cfg['batches']
            if waiting['rate_waiting']!=1:continue
            now=rates('waiting'+str(stage))
            if now['batch_admitted_total']!=stage or now['batch_reserved_tokens']:continue
            observed=call('wait'+str(stage),target)
            assert observed['status']=='in_progress'
            assert observed['request_counts']==dict(total=5,completed=stage,failed=0)
            result['waiting'].append(dict(rate_waiting=waiting['rate_waiting'],
                rate_deferrals=waiting['rate_deferrals'],revision=cfg['current_client_policy']['revision']))
            break
        else:raise TimeoutError('Batch did not wait for available RPM')
        applied=publish(cap,rpm)
        assert applied['revision']==stage and applied['owner']==proc.pid
        result['policies'].append(applied);snapshot()
        print('published',stage,cap,rpm,flush=True)
    for i in range(12):
        time.sleep(1)
        done=call('poll'+str(i),target)
        if done['status'] in ('completed','failed','cancelled','expired'):break
    after=rates('finish')
    assert done['status']=='completed'
    all_rows={}
    for kind,key in [('output','output_file_id'),('errors','error_file_id')]:
        if done.get(key):
            rows=call(kind,'/v1/files/'+done[key]+'/content')
            for row in rows:
                assert row['custom_id'] not in all_rows
                all_rows[row['custom_id']]=row
    assert set(all_rows)==set(entries)
    assert done['request_counts']==dict(total=5,completed=3,failed=2)
    for k in ('large','null'):
        error=all_rows[k]
        assert error['response'] is None and error['error']['code']=='client_output_limit_exceeded'
    total=0
    for k,cap in [('anchor',16),('implicit',48),('small',16)]:
        assert all_rows[k]['response']['status_code']==200
        answer=all_rows[k]['response']['body']
        assert answer['max_output_tokens']==cap
        value,=[x['text'] for x in only(answer,'message')['content'] if x['type']=='output_text']
        result['answers'][k]=value.strip()
        assert value.strip()=='42'
        total+=answer['usage']['total_tokens']
    assert all(not v for k,v in after.items() if not k.startswith('batch_'))
    assert after['batch_admitted_total']==3 and not after['batch_reserved_tokens']
    assert done['usage']['total_tokens']==after['batch_settled_tokens_total']==total and total>0
    assert get('/readyz')[0]==200
    result['status']='PASS'
    snapshot()
    return result
