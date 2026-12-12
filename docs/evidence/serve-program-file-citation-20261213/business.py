"""Follow a programmatic Python file citation through live and stored Responses."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPSConnection
import json
from pathlib import Path
import secrets
import ssl


def frames(raw):
    items = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: ')]
    assert items and [item['sequence_number'] for item in items] == list(range(len(items)))
    return items


def one(output, kind):
    item, = [entry for entry in output if entry['type'] == kind]
    return item


def run(port, ca, keys, model, source, output):
    receipt = source.read_bytes()
    current = json.loads(receipt)['publication']
    rev = current['publication_revision']
    digest = current['primary']
    expected = f'release {rev}\nprimary {digest}\n'.encode()
    link = 'sandbox:/mnt/data/release.txt'
    context = ssl.create_default_context(cafile=ca)
    requests = []
    raw = {}

    def call(name, verb, path, body=None, media='application/json', client='alpha', status=200):
        assert name not in raw and len(requests) < 8
        with closing(HTTPSConnection('127.0.0.1', port, context=context, timeout=150)) as http:
            headers = {'Authorization': 'Bearer ' + keys[client]}
            if body is not None:
                headers['Content-Type'] = media
                if isinstance(body, dict):
                    body = json.dumps(body).encode()
            http.request(verb, '/v1' + path, body, headers)
            response = http.getresponse()
            data = response.read((8 << 20) + 1)
            assert len(data) <= 8 << 20 and not any(k.encode() in data for k in keys.values())
            (output / (name + '.wire.gz')).write_bytes(gzip.compress(data,mtime=0))
            raw[name] = data.decode()
            requests.append(dict(name=name, status=response.status, sha256=hashlib.sha256(data).hexdigest()))
            assert response.status == status,(name,response.status)
            return data

    boundary = 'q4t' + secrets.token_hex(16)
    data = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="issued.json"\r\n'
            'Content-Type: application/json\r\n\r\n').encode() + receipt + f'\r\n--{boundary}--\r\n'.encode()
    file_id = json.loads(call('upload','POST','/files',data,'multipart/form-data; boundary='+boundary))['id']
    code = ("import json\np=json.load(open('/mnt/data/issued.json'))['publication']\n"
            "with open('/mnt/data/release.txt','w') as f:\n"
            " f.write('release %s\\nprimary %s\\n' % (p['publication_revision'],p['primary']))\n"
            "print(json.dumps(dict(revision=p['publication_revision'],artifact='sandbox:/mnt/data/release.txt')))")
    program = 'const r=await tools.code_interpreter({code:'+json.dumps(code)+'}); text(r.logs.trim());'
    prompt = 'Run exactly this JavaScript program once. Then give its JSON result as your final answer.\n'+program
    assert str(rev) not in prompt and digest not in prompt
    schema = {'type':'object','properties':{'revision':{'type':'integer'},'artifact':{'type':'string'}},
              'required':['revision','artifact'],'additionalProperties':False}
    tool = dict(type='code_interpreter',allowed_callers=['programmatic'],container=dict(type='auto',file_ids=[file_id]))
    body = dict(model=model,input=prompt,temperature=0,reasoning=dict(effort='none'),max_output_tokens=750,
                tools=[{'type':'programmatic_tool_calling'},tool],tool_choice={'type':'programmatic_tool_calling'},
                max_tool_calls=2,store=True,stream=True,text=dict(format=dict(type='json_schema',name='release_file',strict=True,schema=schema)),
                include=['code_interpreter_call.outputs'],stream_options=dict(include_obfuscation=False))
    live = frames(call('live','POST','/responses',body))
    assert live[-1]['type']=='response.completed'
    response=live[-1]['response']
    route='/responses/'+response['id']
    assert json.loads(call('stored','GET',route+'?include[]=code_interpreter_call.outputs'))==response
    assert frames(call('replay','GET',route+'?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false'))==live
    items=response['output']
    child, parent, result=(one(items,k) for k in ('code_interpreter_call','program','program_output'))
    part=one(items,'message')['content'][0]
    assert child['status']==result['status']=='completed' and result['call_id']==parent['call_id']
    for value in (part['text'],child['outputs'][0]['logs'],result['result']):
        assert json.loads(value)=={'revision':rev,'artifact':link}
    annotation,=part['annotations']
    added,=[event for event in live if event['type']=='response.output_text.annotation.added']
    assert added['annotation']==annotation and part['text'][annotation['start_index']:annotation['end_index']]==link
    assert annotation['type']=='container_file_citation' and annotation['container_id']==child['container_id'] and annotation['filename']=='release.txt'
    route='/containers/'+annotation['container_id']+'/files/'+annotation['file_id']
    meta=json.loads(call('metadata','GET',route))
    assert meta['id']==annotation['file_id'] and meta['path']=='/mnt/data/release.txt' and meta['bytes']==len(expected)
    assert call('content','GET',route+'/content')==expected
    denied=json.loads(call('foreign','GET',route+'/content',client='beta',status=404))
    missing=json.loads(call('absent','GET',route.rsplit('/',1)[0]+'/cfile_'+'0'*32+'/content',client='beta',status=404))
    assert denied['error']['code']==missing['error']['code'] and digest not in json.dumps(denied)
    (output/'http.json.gz').write_bytes(gzip.compress(json.dumps(raw,separators=(',',':')).encode(),mtime=0))
    return dict(receipt_sha256=hashlib.sha256(receipt).hexdigest(),response=response['id'],parent=parent['call_id'],
                child=child['id'],annotation=annotation,frames=len(live),revision=rev,model_requests=1,requests=requests)
