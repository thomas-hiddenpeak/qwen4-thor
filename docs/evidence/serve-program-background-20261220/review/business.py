"""Private TLS round trip with the real model, an inline CSV and an authenticated child."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import base64
import ssl
from concurrent.futures import ThreadPoolExecutor
import secrets
import time


def run(port, ca, keys, model, out, get, proc, ingress):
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
        assert len(result['requests']) < 12
        check()
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        method, body = 'GET', None
        if payload is not None:
            method = 'POST'
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload, separators=(',', ':')).encode()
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
        value = json.loads(raw)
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
    def metrics(name):
        status,raw=get('/metrics')
        assert status==200
        counters={}
        for tag in ('requests','tokens','reserved_tokens','settled_tokens_total','admitted_total'):
            key='q4t_client_rate_'+tag+'{client="alpha"} '
            line,=[k for k in raw.decode().splitlines() if k.startswith(key)]
            counters[tag]=int(line[len(key):])
        for name0 in ('q4t_active_chats','q4t_text_admission_rejected_total'):
            line,=[k for k in raw.decode().splitlines() if k.startswith(name0+' ')]
            counters[name0]=int(line.split()[1])
        if not name:return counters
        result['counts'][name]=counters
        snapshot()
        return counters
    second=previous('second')
    stored=previous('stored')
    replay=previous('replay')
    fresh=previous('replay','request')
    assert fresh['model']==model and fresh['store'] is False
    fresh.update(background=True,store=True)
    assert not any(metrics('start').values())
    control=dict(request_id='sheet-admission-926',cancel_token=secrets.token_hex(32))
    with ThreadPoolExecutor(1) as pool:
        child=pool.submit(call,'waiting',api,dict(fresh,**control),499)
        for _ in range(80):
            sample=metrics('')
            if sample['q4t_active_chats']==1 and sample['reserved_tokens']>0:break
            if child.done():child.result()
            time.sleep(.07)
        else:raise AssertionError('no admitted sheet')
        metrics('active')
        refused=call('full',api,fresh,503)
        assert refused['error']['code']=='capacity_exhausted'
        assert not any(result['requests'][-1]['preparation'].values())
        cancelled=call('cancel','/v1/requests/cancel',control,202)
        assert cancelled['cancel_requested'] is True
        failure=child.result(timeout=30)
        assert failure['error']['code']=='request_cancelled' and 'id' not in failure
    after=metrics('cancelled')
    assert after['q4t_active_chats']==after['reserved_tokens']==0
    assert after['requests']==after['admitted_total']==after['q4t_text_admission_rejected_total']==1
    assert call('stale','/v1/requests/cancel',control,404)['error']['code']=='request_not_found'
    timeout=call('short',api,dict(fresh,request_timeout_ms=650),408)
    assert timeout['error']['code']=='request_deadline_exceeded' and 'id' not in timeout
    before=metrics('expired')
    assert before['q4t_active_chats']==before['reserved_tokens']==0
    assert before['admitted_total']==before['requests']==2
    pending=call('submit',api,fresh)
    assert pending['status']=='queued'
    target=api+'/'+pending['id']
    for i in range(5):
        time.sleep(3)
        answer=call('poll'+str(i),target)
        if answer['status'] not in ('queued','in_progress'):break
    assert answer['status']=='completed'
    assert only(answer,'program_output')['result']==only(stored,'program_output')['result']
    reply,=[x['text'] for x in only(answer,'message')['content'] if x['type']=='output_text']
    result['answers']['background']=json.loads(reply)
    assert result['answers']['background']=={'declared':219}
    assert answer['usage']['total_tokens']==replay['usage']['total_tokens']
    finish=metrics('finish')
    assert finish['requests']==finish['admitted_total']==3 and not finish['reserved_tokens']
    assert finish['tokens']==finish['settled_tokens_total']==before['tokens']+answer['usage']['total_tokens']
    assert finish['q4t_active_chats']==0 and finish['q4t_text_admission_rejected_total']==1
    assert call('preserved',api+'/'+second['id'])['output']==second['output']
    result['status']='PASS'
    snapshot()
    return result
