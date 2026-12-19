"""Private TLS round trip with the real model, a previously queued Batch and a direct Response."""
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

    seed=json.loads((out/'seed.json').read_bytes())
    result['seed']=seed
    endpoint='/v1/batches/'+seed['batch']
    for i in range(12):
        time.sleep(1)
        done=call('poll'+str(i),endpoint)
        if done['status'] in ('completed','failed','cancelled','expired'):break
    limited=call('online',api+'/'+seed['online'])
    stored=call('original',api+'/'+seed['original'])
    rows=[]
    if done.get('output_file_id'):
        rows=call('output','/v1/files/'+done['output_file_id']+'/content')
    if done.get('error_file_id'):
        call('errors','/v1/files/'+done['error_file_id']+'/content')
    after=rates('finish')
    assert limited['status']=='failed' and limited['error']['code']=='server_error' and limited['error']['type']=='background_restore_rejected'
    assert not limited['output'] and limited['max_output_tokens']==96
    assert done['status']=='completed'
    assert done['request_counts']==dict(total=1,completed=1,failed=0)
    row,=rows
    assert row['custom_id']=='legacy' and row['response']['status_code']==200
    answer=row['response']['body']
    for value in (stored,answer):
        assert value['id']==seed['original'] and value['max_output_tokens']==16
        assert value['usage']==answer['usage']
        piece,=[x['text'] for x in only(value,'message')['content'] if x['type']=='output_text']
        assert piece.strip()=='42'
    result['answers']['legacy']=piece.strip()
    assert all(not v for k,v in after.items() if not k.startswith('batch_'))
    assert after['batch_admitted_total']==1 and not after['batch_reserved_tokens']
    assert done['usage']['total_tokens']==after['batch_settled_tokens_total']==answer['usage']['total_tokens']>0
    assert get('/readyz')[0]==200
    result['status']='PASS'
    snapshot()
    return result
