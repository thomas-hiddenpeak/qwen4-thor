"""Private TLS round trip with the real model, an inline CSV and an authenticated child."""
from contextlib import closing
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import base64
import ssl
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
        assert len(result['requests']) < 14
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
        result['counts'][name]=counters
        snapshot()
        return counters
    second=previous('second')
    stored=previous('stored')
    replay=previous('replay')
    fresh=previous('replay','request')
    assert fresh['model']==model and fresh['store'] is False
    assert call('reopen',api+'/'+second['id'])['output']==second['output']
    assert not any(metrics('start').values())
    fresh.update(background=True, store=True)
    pending=call('submit',api,fresh)
    assert pending['status']=='queued' and pending['background'] and pending['id']!=second['id']
    charged=result['requests'][-1]['preparation']
    assert charged==records['requests'][3]['preparation']
    target=api+'/'+pending['id']
    for i in range(6):
        time.sleep(3)
        answer=call('poll'+str(i),target)
        if answer['status'] not in ('queued','in_progress'):break
    assert answer['status']=='completed',answer.get('error')
    assert only(answer,'program_output')['result']==only(stored,'program_output')['result']
    reply,=[x['text'] for x in only(answer,'message')['content'] if x['type']=='output_text']
    result['answers']['background']=json.loads(reply)
    assert result['answers']['background']=={'declared':219}
    assert answer['usage']['input_tokens']==stored['usage']['input_tokens']+charged['Input-Tokens']
    assert answer['usage']['output_tokens']==stored['usage']['output_tokens']+charged['Output-Tokens']
    assert answer['usage']['total_tokens']==replay['usage']['total_tokens']
    after=metrics('success')
    assert after['requests']==after['admitted_total']==1 and not after['reserved_tokens']
    assert after['tokens']==after['settled_tokens_total']==answer['usage']['total_tokens']
    call('other',target,status=404,owner='beta')
    changed=json.loads(json.dumps(fresh))
    bad=next(item for item in changed['input'] if item.get('type')=='function_call_output')
    binary=base64.b64decode(bad['output'][0]['file_data'],validate=True)
    assert binary.count(b'219')==1
    bad['output'][0]['file_data']=base64.b64encode(binary.replace(b'219',b'220')).decode()
    mismatch=call('changed',api,changed,400)
    assert mismatch['error']['code']=='invalid_program_state'
    assert mismatch['error']['param']=='input[%d]' % next(i for i,k in enumerate(changed['input'])
                                                     if k.get('call_id')==only(second,'function_call')['call_id'])
    cost=result['requests'][-1]['preparation']
    assert cost['Model-Steps']==1
    limited=call('limited',api,fresh,429)
    assert limited['error']['code']=='client_rpm_exhausted'
    assert not any(result['requests'][-1]['preparation'].values())
    assert call('preserved',api+'/'+second['id'])['output']==second['output']
    assert call('read',target)['output']==answer['output']
    finish=metrics('finish')
    assert finish['requests']==finish['admitted_total']==2 and not finish['reserved_tokens']
    assert finish['tokens']==finish['settled_tokens_total']==after['tokens']+cost['Input-Tokens']+cost['Output-Tokens']
    result['status']='PASS'
    snapshot()
    return result
