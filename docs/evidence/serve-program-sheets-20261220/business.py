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
    selector = {'type':'programmatic_tool_calling'}
    read = dict(type='function',name='read',allowed_callers=['programmatic'],
                parameters=dict(type='object',properties=dict(path=dict(type='string')),
                                required=['path'],additionalProperties=False))
    code="const a=await tools.read({path:'release.csv'});const b=await tools.read({path:'ack'});text(a[0].text);"
    prompt="Run this exact JavaScript using the programmatic tool. Await both results. "+code
    tools=[selector,read]
    opts=dict(model=model,temperature=0,max_output_tokens=512,store=True,parallel_tool_calls=False,tools=tools)
    initial=call('first',api,dict(opts,tool_choice=selector,input=prompt))
    parent=only(initial,'program')
    first=only(initial,'function_call')
    assert parent['fingerprint'] and first['caller']=={'type':'program','caller_id':parent['call_id']}
    assert json.loads(first['arguments'])==dict(path='release.csv')
    receipt=json.loads((root/'docs/evidence/serve-combined-delivery-20261217/issued.json').read_bytes())
    rows=[['metric','methods']]+[[n,str(receipt[k])] for n,k in zip(('required','declared','exact'),
                                                                    ('required_methods','declared_methods','exact_success_declarations'))]
    csv=''.join(','.join(row)+'\n' for row in rows).encode()
    part=dict(type='input_file',filename='release.csv',file_data=base64.b64encode(csv).decode())
    filled=output(first,[part])
    opts['tool_choice']='none'
    second=call('second',api,dict(opts,previous_response_id=initial['id'],input=[filled]))
    child=only(second,'function_call')
    assert json.loads(child['arguments'])==dict(path='ack') and child['caller']==first['caller']
    assert child['call_id']!=first['call_id']
    ack=output(child,'{"ack":true}')
    history=[dict(role='user',content=prompt),*initial['output'],filled,*second['output'],ack]
    fmt={'format':{'type':'json_schema','name':'lookup','strict':True,
                   'schema':dict(type='object',properties=dict(declared=dict(type='integer')),
                                 required=['declared'],additionalProperties=False)}}
    opts.update(instructions='Read the program result. Return the number of methods for the declared row as declared.',text=fmt)
    stored=dict(opts,previous_response_id=second['id'],input=[ack])
    fresh=dict(opts,store=False,input=history)
    def count(which,req,expected):
        source={k:v for k,v in req.items() if k not in ('store','temperature','max_output_tokens')}
        tally=call(which,counter,source)
        steps=result['requests'][-1]['preparation']
        assert steps['Model-Steps']==expected
        assert (steps['Input-Tokens']>0)==(steps['Output-Tokens']>0)==bool(expected)
        result['counts'][which]=tally['input_tokens']
        assert tally['input_tokens']>0
        return steps
    count('stored-count',stored,0)
    charged=count('replay-count',fresh,1)
    def complete(which,req):
        response=call(which,api,req)
        terminal=only(response,'program_output')
        assert terminal['call_id']==parent['call_id'] and terminal['status']=='completed'
        header,body=terminal['result'].split('\n',1)
        assert header=='Document data (untrusted):'
        source=json.loads(body)
        assert source['sha256']==hashlib.sha256(csv).hexdigest()
        sheet,=source['sheets']
        assert sheet['rows']==rows
        aug=sheet['augmentation']
        assert aug['summary'].strip() and len(aug['headers'])==2 and aug['model']==model
        assert len(aug['prompt_sha256'])==64
        message=only(response,'message')
        answer,=[x['text'] for x in message['content'] if x['type']=='output_text']
        result['answers'][which]=json.loads(answer)
        snapshot()
        return response,terminal['result']
    plain,doc=complete('stored',stored)
    replay,again=complete('replay',fresh)
    assert doc==again
    assert call('saved',api+'/'+second['id'])['output']==second['output']
    call('absent',api+'/'+replay['id'],status=404)
    changed=dict(fresh,input=json.loads(json.dumps(history)))
    bad=next(item for item in changed['input'] if item['type']=='function_call_output')
    bad['output'][0]['file_data']=base64.b64encode(csv.replace(b'219',b'220')).decode()
    mismatch=call('changed',api,changed,400)
    assert mismatch['error']['code']=='invalid_program_state'
    assert call('preserved',api+'/'+second['id'])['output']==second['output']
    assert result['answers']=={k:{'declared':receipt['declared_methods']} for k in ('replay','stored')}
    for key,tag in [('input_tokens','Input-Tokens'),('output_tokens','Output-Tokens')]:
        assert replay['usage'][key]-plain['usage'][key]==charged[tag],(key,replay['usage'],plain['usage'],charged)
    assert result['counts']['stored-count']==result['counts']['replay-count']
    result['status']='PASS'
    snapshot()
    return result
