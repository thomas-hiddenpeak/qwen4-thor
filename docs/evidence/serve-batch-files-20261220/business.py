"""Private TLS round trip with the real model, an inline CSV and an authenticated child."""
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
    def call(name, path, payload=None, status=200, owner='alpha', method='GET'):
        assert len(result['requests']) < 24
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        body = None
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
    def output(child,value):
        return dict(type='function_call_output',call_id=child['call_id'],caller=child['caller'],output=value)
    prior = root/'.q4t-work/serve-program-sheets-20261220/verified/after/http'
    def previous(name,kind='wire'):
        return json.loads((prior/(name+'.'+kind)).read_bytes())
    prior_result=json.loads((prior/'result.json').read_bytes())
    assert prior_result['model_exit']==0 and prior_result['protected_unchanged'] and prior_result['ports_free']
    records=json.loads((prior/'business.json').read_bytes())
    assert records['answers']=={k:{'declared':219} for k in ('replay','stored')}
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
    data=previous('replay','request')
    assert not data['store'] and data['model']==model
    result.update(policies=[],waiting=[])
    ack=b'{"ack":true}'
    proof=(b'--batch\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data'
           b'\r\n--batch\r\nContent-Disposition: form-data; name="file"; filename="ack.txt"'
           b'\r\n\r\n'+ack+b'\r\n--batch--\r\n')
    upload=call('upload','/v1/files',proof)
    assert upload['bytes']==len(ack) and upload['purpose']=='user_data'
    fid=upload['id']
    assert data['input'][-1]['type']=='function_call_output' and data['max_output_tokens']==512
    data['input'][-1]['output']=[dict(type='input_file',file_id=fid)]
    background=dict(data,background=True,store=True)
    bad=json.loads(json.dumps(data))
    part=next(x for x in bad['input'] if x.get('type')=='function_call_output')['output'][0]
    binary=base64.b64decode(part['file_data'],validate=True)
    assert binary.count(b'219')==1
    part['file_data']=base64.b64encode(binary.replace(b'219',b'220')).decode()
    anchor=dict(model=model,store=False,reasoning={'effort':'none'},temperature=0,max_output_tokens=16,
                input='Return just the integer 42. Do not include any labels, punctuation or explanation.')
    entries={'anchor':anchor,'wrong':bad,'foreground':data,'wrong-bg':dict(bad,background=True,store=True),
             'background':background}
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
    for i in range(80):
        assert time.monotonic()-start < 40
        time.sleep(.3)
        status,raw=get('/v1/config')
        assert status==200
        cfg=json.loads(raw)
        waiting=cfg['batches']
        if waiting['rate_waiting']!=1:continue
        now=rates('waiting1')
        if now['batch_admitted_total']!=1 or now['batch_reserved_tokens']:continue
        observed=call('wait1',target)
        assert observed['status']=='in_progress'
        assert observed['request_counts']==dict(total=5,completed=1,failed=0)
        result['waiting'].append(dict(rate_waiting=waiting['rate_waiting'],
            rate_deferrals=waiting['rate_deferrals'],revision=cfg['current_client_policy']['revision']))
        break
    else:raise TimeoutError('Batch did not wait for available RPM')
    path='/v1/files/'+fid
    call('foreign',path,status=404,owner='beta')
    assert call('remove',path,method='DELETE')['deleted']
    call('gone',path,status=404)
    applied=publish(512,5)
    assert applied['revision']==1 and applied['owner']==proc.pid
    result['policies'].append(applied);snapshot()
    for i in range(10):
        time.sleep(10)
        done=call('poll'+str(i),target)
        print(done['status'],done.get('request_counts'),flush=True)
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
    for k in ('wrong','wrong-bg'):
        error=all_rows[k]['response']
        assert error['status_code']==400
        assert error['body']['error']['code']=='invalid_program_state'
        assert error['body']['error']['param']=='input[6]'
    answers={}
    first=all_rows['anchor']['response']['body']
    assert only(first,'message')['content'][0]['text']=='42'
    result['answers']['anchor']=42
    for k in ('foreground','background'):
        assert all_rows[k]['response']['status_code']==200
        answer=answers[k]=all_rows[k]['response']['body']
        assert only(answer,'program_output')['result']==only(previous('stored'),'program_output')['result']
        value,=[x['text'] for x in only(answer,'message')['content'] if x['type']=='output_text']
        result['answers'][k]=json.loads(value)
        assert result['answers'][k]=={'declared':219}
        assert not any(k in json.dumps(answer) for k in ('batch_sources','batch_file_id','input_snapshot_'))
        assert answer['usage']['total_tokens']>615
    reply=call('read',api+'/'+answers['background']['id'])
    assert reply['output']==answers['background']['output']
    assert reply['usage']==answers['background']['usage']
    call('cross-response',api+'/'+reply['id'],status=404,owner='beta')
    call('unstored',api+'/'+answers['foreground']['id'],status=404)
    assert all(not v for k,v in after.items() if not k.startswith('batch_'))
    assert after['batch_admitted_total']==5 and not after['batch_reserved_tokens']
    paid=sum(ans['usage']['total_tokens'] for ans in [first,*answers.values()])
    result['succeeded_usage']=paid
    result['rejected_usage']=after['batch_settled_tokens_total']-paid
    assert result['rejected_usage']==2*(445+170)
    assert done['usage']['total_tokens']==after['batch_settled_tokens_total']
    result['status']='PASS'
    snapshot()
    return result
