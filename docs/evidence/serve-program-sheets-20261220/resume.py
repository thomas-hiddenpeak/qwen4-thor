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
    prior = out.parents[2]/'verified/after/http'
    def previous(name,kind='wire'):
        return json.loads((prior/(name+'.'+kind)).read_bytes())
    first_run=json.loads((prior/'result.json').read_bytes())
    assert first_run['model_exit']==0 and first_run['protected_unchanged'] and first_run['ports_free']
    records=json.loads((prior/'business.json').read_bytes())
    assert records['answers']=={k:{'declared':219} for k in ('replay','stored')}
    assert records['counts']['stored-count']==records['counts']['replay-count']
    stored=previous('stored')
    replay=previous('replay')
    charged=records['requests'][3]['preparation']
    assert charged['Model-Steps']==1
    for key,tag in [('input_tokens','Input-Tokens'),('output_tokens','Output-Tokens')]:
        assert replay['usage'][key]-stored['usage'][key]==charged[tag]
    assert only(stored,'program_output')['result']==only(replay,'program_output')['result']
    second=previous('second')
    assert call('reopen',api+'/'+second['id'])['output']==second['output']
    fresh=previous('replay','request')
    changed=json.loads(json.dumps(fresh))
    bad=next(item for item in changed['input'] if item.get('type')=='function_call_output')
    binary=base64.b64decode(bad['output'][0]['file_data'],validate=True)
    assert binary.count(b'219')==1
    bad['output'][0]['file_data']=base64.b64encode(binary.replace(b'219',b'220')).decode()
    mismatch=call('changed',api,changed,400)
    assert mismatch['error']['code']=='invalid_program_state'
    assert mismatch['error']['param']=='input[%d]' % next(i for i,k in enumerate(changed['input'])
                                                     if k.get('call_id')==only(second,'function_call')['call_id'])
    assert call('preserved',api+'/'+second['id'])['output']==second['output']
    recounted=call('recount',counter,previous('stored-count','request'))
    assert recounted==previous('stored-count')
    assert not any(result['requests'][-1]['preparation'].values())
    again=call('corrected',api,fresh)
    assert only(again,'program_output')['result']==only(stored,'program_output')['result']
    reply,=[x['text'] for x in only(again,'message')['content'] if x['type']=='output_text']
    result['answers']['corrected']=json.loads(reply)
    assert result['answers']['corrected']=={'declared':219}
    call('absent-after',api+'/'+again['id'],status=404)
    result['status']='PASS'
    snapshot()
    return result
