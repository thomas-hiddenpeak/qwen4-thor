"""A fixed local record read, once, after confirming the authorized program child."""
from contextlib import closing
import gzip
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
SOURCE = ROOT / 'docs/evidence/serve-storage-guard-release-20261216/issued.json'
CODE = 'const r = await tools.read_release({}); text(r.revision);'
CHOICE = dict(type='programmatic_tool_calling')


def record():
    return dict(revision=json.loads(SOURCE.read_bytes())['publication']['publication_revision'])


def bodies(model):
    schema = dict(type='object', properties=dict(revision=dict(type='integer')),
                  required=['revision'], additionalProperties=False)
    fn = dict(type='function', name='read_release', allowed_callers=['direct','programmatic'],
              description='Read the current published q4t release revision from the project register.',
              strict=True, parameters=dict(type='object', properties={}, required=[], additionalProperties=False),
              output_schema=schema)
    common = dict(model=model, temperature=0, reasoning=dict(effort='none'), store=True, max_output_tokens=256,
                  tools=[CHOICE,fn], tool_choice=CHOICE, parallel_tool_calls=False, max_tool_calls=1)
    prompt = 'Read the registered q4t release revision with a JavaScript program. Run exactly this code: '
    dispatch = dict(common,input=prompt+CODE,stream=False)
    answer = dict(common, text=dict(format=dict(type='json_schema',name='release',strict=True,schema=schema)),
                  instructions='Use the integer emitted by the completed program as the value of revision. '
                  'Reply with the requested JSON object only, without calling any additional tool.',
                  stream=True, stream_options=dict(include_obfuscation=False))
    return dispatch,answer


def events(wire):
    return [json.loads(line[5:]) for line in wire.splitlines() if line.startswith('data: {')]


def child_of(first):
    assert first['status']=='completed' and first['tool_choice']==CHOICE
    parent,child=first['output']
    assert parent['type']=='program' and parent['code'].strip()==CODE and parent['fingerprint']
    assert child['type']=='function_call' and child['status']=='completed'
    assert child['caller']==dict(type='program',caller_id=parent['call_id'])
    assert child['name']=='read_release' and child['call_id'] and json.loads(child['arguments'])=={}
    return child


def submit(follow, first, child, value):
    follow.update(previous_response_id=first['id'],input=[dict(type='function_call_output',
                  call_id=child['call_id'],caller=child['caller'],output=json.dumps(value))])


def check(wire, value):
    dispatch,follow=bodies(wire['dispatch']['request']['model'])
    assert dispatch==wire['dispatch']['request']
    first=json.loads(wire['dispatch']['body'])
    child=child_of(first)
    submit(follow,first,child,value)
    assert follow==wire['answer']['request']
    rows=events(wire['answer']['body'])
    assert [r['sequence_number'] for r in rows]==list(range(len(rows)))
    assert rows[-1]['type']=='response.completed'
    final=rows[-1]['response']
    assert final['status']=='completed' and final['previous_response_id']==first['id']
    saved=json.loads(wire['saved']['body'])
    assert saved['id']==final['id'] and saved['output']==final['output'] and saved['text']==final['text']
    assert wire['foreign']['status']==404 and wire['foreign']['tenant']=='beta'
    for item in (first,final,saved):
        assert item['tool_choice']==CHOICE and item['parallel_tool_calls'] is False and item['max_tool_calls']==1
    output,message=final['output']
    assert output['type']=='program_output' and output['call_id']==child['caller']['caller_id']
    assert output['status']=='completed' and output['result']==str(value['revision'])
    assert message['type']=='message' and message['role']=='assistant'
    answer=message['content'][0]['text']
    assert answer==''.join(r['delta'] for r in rows if r['type']=='response.output_text.delta')
    assert final['text']['format']==follow['text']['format']
    return dict(model_requests=2,requests=4,transport='https',events=len(rows),direct_calls=0,children=1,
                foreign=404,stored=True,answer=json.loads(answer),expected=value)


def run(front, cert, keys, model, out):
    dispatch, follow = bodies(model)
    context = ssl.create_default_context(cafile=cert)
    wire = {}
    def send(label, url, request=None, tenant='alpha', expected=200):
        method = 'POST' if request else 'GET'
        payload = json.dumps(request).encode() if request else None
        headers = {'Authorization':'Bearer '+keys[tenant]}
        if payload:
            headers['Content-Type']='application/json'
        with closing(HTTPSConnection('127.0.0.1', front, context=context, timeout=150)) as connection:
            connection.request(method, '/v1'+url, payload, headers)
            response=connection.getresponse()
            data=response.read(8<<20)
            assert not response.read(1) and not any(k.encode() in data for k in keys.values())
            wire[label]=dict(method=method,path='/v1'+url,tenant=tenant,status=response.status,
                             request=request,body=data.decode())
            (out/'http.json.gz').write_bytes(gzip.compress(json.dumps(wire).encode(),mtime=0))
            assert response.status==expected,(label,response.status,data[:300])
            return data.decode()

    first=json.loads(send('dispatch','/responses',dispatch))
    child=child_of(first)
    value=record()
    submit(follow, first, child, value)
    rows=events(send('answer','/responses',follow))
    assert rows[-1]['type']=='response.completed',rows[-1]['type']
    path='/responses/'+rows[-1]['response']['id']
    send('saved',path)
    send('foreign',path,tenant='beta',expected=404)
    return check(wire,value)
