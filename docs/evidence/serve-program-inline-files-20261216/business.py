"""The only tool reads a fixed clip from an earlier, independently checked image pair."""
import base64
from contextlib import closing
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / '.git').exists())
SOURCE = ROOT / 'docs/evidence/serve-matroska-selection-20261215'
CODE = 'const r = await tools.read_clip({}); file(r.clip);'


def clip():
    requests = json.loads(gzip.decompress((SOURCE/'requests.json.gz').read_bytes()))
    template = requests['h264_response']
    content = template['input'][0]['content']
    data = content[0]['file_data']
    assert data.startswith('data:video/x-matroska;base64,')
    with tarfile.open(SOURCE/'fixtures.tar.gz') as archive:
        image = archive.extractfile('inputs/first.mkv').read()
        assert image == base64.b64decode(data.split(',')[1], validate=True)
    return data, content[1]['text'], template['text'], sha256(image).hexdigest()


def bodies(model):
    data, question, text, _ = clip()
    fn = dict(type='function', name='read_clip', allowed_callers=['programmatic'],
              description='Return the original local test video in the clip field as a base64 data URL.',
              strict=True, parameters=dict(type='object', properties={}, required=[], additionalProperties=False),
              output_schema=dict(type='object', properties=dict(clip=dict(type='string')),
                                 required=['clip'], additionalProperties=False))
    common = dict(model=model, temperature=0, reasoning=dict(effort='none'), store=True, max_output_tokens=256,
                  tools=[dict(type='programmatic_tool_calling'), fn], max_tool_calls=1)
    prompt = 'Use a JavaScript program to read the actual video. Run this code exactly, without inventing its result: '
    dispatch = dict(common, input=prompt + CODE, tool_choice=dict(type='programmatic_tool_calling'),
                    stream=False, parallel_tool_calls=False)
    answer = dict(common, tool_choice='none', text=text, instructions=question + ' Do not call another tool.',
                  stream=True, stream_options=dict(include_obfuscation=False))
    return dispatch, answer, dict(clip=data)


def events(wire):
    return [json.loads(line[5:]) for line in wire.splitlines() if line.startswith('data: {')]


def check(wire):
    dispatch, follow, record = bodies(wire['dispatch']['request']['model'])
    assert wire['dispatch']['request'] == dispatch
    first = json.loads(wire['dispatch']['body'])
    parent, child = check_call(first)
    submit(follow, first, child, record)
    assert follow == wire['answer']['request']
    rows = events(wire['answer']['body'])
    assert [r['sequence_number'] for r in rows] == list(range(len(rows)))
    assert rows[-1]['type'] == 'response.completed'
    final = rows[-1]['response']
    assert final['status']=='completed' and final['previous_response_id']==first['id']
    saved = json.loads(wire['saved']['body'])
    assert saved['id']==final['id'] and saved['output']==final['output'] and saved['text']==final['text']
    assert wire['foreign']['status']==404 and wire['foreign']['tenant']=='beta'
    output, message = final['output']
    assert output['type']=='program_output' and output['call_id']==parent['call_id'] and output['status']=='completed'
    prefix = 'q4t_program_content_v1\n'
    assert output['result'].startswith(prefix) and record['clip'] not in output['result']
    parts = json.loads(output['result'][len(prefix):])
    video, = [p for p in parts if p['type']=='input_video_frames']
    count = len(video['video_frames'])
    assert count>1 and len(video['video_timestamps'])==count
    assert all(x<y for x,y in zip(video['video_timestamps'], video['video_timestamps'][1:]))
    assert message['type']=='message' and message['role']=='assistant'
    answer = message['content'][0]['text']
    assert answer == ''.join(r['delta'] for r in rows if r['type']=='response.output_text.delta')
    assert final['text']['format']==follow['text']['format']
    return dict(model_requests=2,requests=4,transport='https',events=len(rows),frames=count,
                source_sha256=clip()[3],output_sha256=sha256(output['result'].encode()).hexdigest(),
                foreign=404,stored=True,answer=json.loads(answer),expected=dict(start='red',end='blue'))


def check_call(first):
    assert first['status']=='completed'
    parent, child = first['output']
    assert parent['type']=='program' and child['type']=='function_call' and child['status']=='completed'
    assert child['caller']==dict(type='program',caller_id=parent['call_id'])
    assert child['name']=='read_clip' and json.loads(child['arguments'])=={}
    return parent, child


def submit(follow, first, child, record):
    follow.update(previous_response_id=first['id'],input=[dict(type='function_call_output',
                  call_id=child['call_id'],caller=child['caller'],output=json.dumps(record))])


def run(front, cert, keys, model, out):
    dispatch, follow, record = bodies(model)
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
    parent, child=check_call(first)
    submit(follow, first, child, record)
    rows=events(send('answer','/responses',follow))
    assert rows[-1]['type']=='response.completed',rows[-1]['type']
    path='/responses/'+rows[-1]['response']['id']
    send('saved',path)
    send('foreign',path,tenant='beta',expected=404)
    return check(wire)
