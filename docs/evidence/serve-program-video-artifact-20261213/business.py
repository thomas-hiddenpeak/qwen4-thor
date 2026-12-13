"""Return a binary video file from a real programmatic Python tool call."""
from base64 import b64encode
from contextlib import closing
import gzip
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import secrets
import ssl
import struct

FIXTURE = 'tests/fixtures/file_video/transition.mp4'
MARKER = b'q4t-tool-output'
LINK = 'sandbox:/mnt/data/result.mp4'


def expected_bytes(source):
    return source + struct.pack('>I4s', len(MARKER) + 8, b'free') + MARKER


def tool_code():
    return "\n".join((
        "import json",
        "data = open('/mnt/data/input.mp4', 'rb').read()",
        "note = b'q4t-tool-output'",
        "tagged = data + (len(note)+8).to_bytes(4,'big') + b'free' + note",
        "with open('/mnt/data/result.mp4','wb') as output:",
        "    output.write(tagged)",
        "print(json.dumps({'bytes':len(tagged),'artifact':'sandbox:/mnt/data/result.mp4'}))",
    ))


def request_body(model, file_id):
    program = 'const r=await tools.code_interpreter({code:'+json.dumps(tool_code())+'}); text(r.logs.trim());'
    tool = dict(type='code_interpreter', allowed_callers=['programmatic'],
                container=dict(type='auto', file_ids=[file_id]))
    schema = dict(type='object', properties={'bytes':{'type':'integer'},'artifact':{'type':'string'}},
                  required=['bytes','artifact'], additionalProperties=False)
    return dict(model=model,input='Run exactly this JavaScript program once. Then give its JSON result as your final answer.\n'+program,
                temperature=0,reasoning=dict(effort='none'),max_output_tokens=800,
                tools=[{'type':'programmatic_tool_calling'},tool],tool_choice={'type':'programmatic_tool_calling'},
                max_tool_calls=2,store=True,stream=True,include=['code_interpreter_call.outputs'],
                text=dict(format=dict(type='json_schema',name='video_file',strict=True,schema=schema)),
                stream_options=dict(include_obfuscation=False))


def frames(wire):
    events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith(b'data: {')]
    assert [e['sequence_number'] for e in events] == list(range(len(events)))
    return events


def output_ids(events, stored, expected_size):
    assert events[-1]['type'] == 'response.completed' and events[-1]['response'] == stored
    output = stored['output']
    def one(kind):
        value, = (item for item in output if item['type'] == kind)
        return value
    parent, child, result = (one(k) for k in ('program','code_interpreter_call','program_output'))
    assert child['status'] == result['status'] == 'completed' and parent['call_id'] == result['call_id']
    message = one('message')['content'][0]
    expected = {'bytes':expected_size, 'artifact':LINK}
    for text in (message['text'],child['outputs'][0]['logs'],result['result']):
        assert json.loads(text) == expected
    annotation, = message['annotations']
    added, = [e for e in events if e['type']=='response.output_text.annotation.added']
    assert annotation == added['annotation'] and annotation['type'] == 'container_file_citation'
    assert annotation['container_id'] == child['container_id'] and annotation['filename'] == 'result.mp4'
    assert message['text'][annotation['start_index']:annotation['end_index']] == LINK
    return parent['call_id'], child['id'], annotation


def run(port, ca, keys, model, source, output):
    fixture = Path.cwd()/FIXTURE
    data = fixture.read_bytes()
    expected = expected_bytes(data)
    context = ssl.create_default_context(cafile=ca)
    requests, raw = [], {}
    def call(name, verb, path, body=None, media='application/json', client='alpha', status=200):
        assert len(requests)<9 and name not in raw
        headers = {'Authorization':'Bearer '+keys[client]}
        if body is not None:
            headers['Content-Type'] = media
            if isinstance(body,dict):
                body=json.dumps(body).encode()
        with closing(HTTPSConnection('127.0.0.1',port,context=context,timeout=(360 if name == 'live' else 120))) as http:
            http.request(verb,'/v1'+path,body,headers)
            reply=http.getresponse()
            wire=reply.read((8 << 20)+1)
            assert len(wire)<=8<<20 and not any(key.encode() in wire for key in keys.values())
            (output/(name+'.wire.gz')).write_bytes(gzip.compress(wire,mtime=0))
            requests.append(dict(name=name,method=verb,path=path,status=reply.status,sha256=sha256(wire).hexdigest(),
                                 mime=reply.getheader('Content-Type')))
            raw[name]=b64encode(wire).decode() if name.startswith('download') else wire.decode()
            assert reply.status==status,(name,reply.status)
            return wire
    boundary=secrets.token_hex(20)
    multipart=(f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
               f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="input.mp4"\r\n'
               'Content-Type: video/mp4\r\n\r\n').encode()+data+f'\r\n--{boundary}--\r\n'.encode()
    file_id=json.loads(call('upload','POST','/files',multipart,'multipart/form-data; boundary='+boundary))['id']
    body=request_body(model,file_id)
    assert str(len(expected)) not in body['input'] and sha256(expected).hexdigest() not in body['input']
    wire=call('live','POST','/responses',body)
    events=frames(wire)
    rid=events[-1]['response']['id']
    route='/responses/'+rid
    saved=json.loads(call('saved','GET',route+'?include[]=code_interpreter_call.outputs'))
    replay=call('replay','GET',route+'?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false')
    assert frames(replay)==events
    parent,child,annotation=output_ids(events,saved,len(expected))
    file_route='/containers/'+annotation['container_id']+'/files/'+annotation['file_id']
    meta=json.loads(call('metadata','GET',file_route))
    assert meta['id']==annotation['file_id'] and meta['container_id']==annotation['container_id']
    assert meta['bytes']==len(expected) and meta['path']=='/mnt/data/result.mp4'
    for name in ('download','download_again'):
        assert call(name,'GET',file_route+'/content')==expected
    absent=file_route.rsplit('/',1)[0]+'/cfile_'+'0'*32+'/content'
    errors=[json.loads(call(n,'GET',path,client='beta',status=404))['error']['code']
            for n,path in [('foreign',file_route+'/content'),('absent',absent)]]
    assert errors[0]==errors[1]
    (output/'http.json.gz').write_bytes(gzip.compress(json.dumps(raw,separators=(',',':')).encode(),mtime=0))
    return dict(fixture=FIXTURE,source_sha256=sha256(data).hexdigest(),bytes=len(expected),
                output_sha256=sha256(expected).hexdigest(),input_size=len(data),response=rid,parent=parent,
                child=child,annotation=annotation,model_requests=1,events=len(events),requests=requests)
