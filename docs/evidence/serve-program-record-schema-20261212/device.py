"""Read an actual q4t release record through programmatic Python and strict Responses output."""
import gzip
import hashlib
from http.client import HTTPSConnection
import importlib.util
import json
from pathlib import Path
import secrets
import ssl

ROOT = Path(__file__).resolve().parent
while not (ROOT / 'tools/evalscope/gpu_exclusive.py').is_file():
    if ROOT == ROOT.parent:
        raise RuntimeError('q4t checkout not found')
    ROOT = ROOT.parent
BASE = ROOT / 'docs/evidence/serve-program-python-20261212/device.py'
spec = importlib.util.spec_from_file_location('program_python_device', BASE)
original = importlib.util.module_from_spec(spec)
spec.loader.exec_module(original)
SOURCE = ROOT / 'docs/evidence/serve-audio-shell-release-20261212/issued.json'
FORMAT = dict(type='json_schema', name='project_release', strict=True, schema={
    'type': 'object', 'properties': {'revision': {'type': 'integer'}, 'primary_prefix': {'type': 'string'}},
    'required': ['revision', 'primary_prefix'], 'additionalProperties': False})


def expected(source):
    record = json.loads(source)['publication']
    return dict(revision=record['publication_revision'], primary_prefix=record['primary'][:12])


def project_response(port, ca, keys, sdks, out):
    context = ssl.create_default_context(cafile=ca)
    requests = []
    def call(name, method, path, body=None, owner='alpha', status=200, content='application/json'):
        headers = {'Authorization': 'Bearer ' + keys[owner]}
        if body is not None:
            headers['Content-Type'] = content
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        conn = HTTPSConnection('127.0.0.1', port, context=context, timeout=180)
        try:
            conn.request(method, '/v1' + path, body, headers)
            res = conn.getresponse()
            raw = res.read(8 << 20)
            assert len(raw) < 8 << 20 and all(k.encode() not in raw for k in keys.values())
            (out / (name + '.wire.gz')).write_bytes(gzip.compress(raw, mtime=0))
            requests.append(dict(name=name, status=res.status, sha256=hashlib.sha256(raw).hexdigest()))
            assert res.status == status, (name, res.status)
            return raw
        finally:
            conn.close()

    source = SOURCE.read_bytes()
    answer = expected(source)
    boundary = 'q4t' + secrets.token_hex(12)
    upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nuser_data\r\n'
              f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="issued.json"\r\n'
              'Content-Type: application/json\r\n\r\n').encode() + source + f'\r\n--{boundary}--\r\n'.encode()
    file_id = json.loads(call('file', 'POST', '/files', upload, content='multipart/form-data; boundary=' + boundary))['id']
    code = ("import json\np=json.load(open('/mnt/data/issued.json'))['publication']\n"
            "print(json.dumps(dict(revision=p['publication_revision'],primary_prefix=p['primary'][:12])))")
    program = 'const r=await tools.code_interpreter({code:' + json.dumps(code) + '}); text(r.logs.trim());'
    body = dict(model='qwen3.8-flash-next', tools=[{'type': 'programmatic_tool_calling'},
        {'type': 'code_interpreter', 'allowed_callers': ['programmatic'], 'container': {'type': 'auto', 'file_ids': [file_id]}}],
        tool_choice={'type': 'programmatic_tool_calling'}, temperature=0, reasoning={'effort': 'none'},
        max_output_tokens=550, max_tool_calls=2, store=True, include=['code_interpreter_call.outputs'],
        text={'format': FORMAT}, stream=True, stream_options={'include_obfuscation': False},
        input='Use a single JavaScript program with exactly the following code. Then return its JSON result as your final answer.\n' + program)
    assert answer['primary_prefix'] not in json.dumps(body) and str(answer['revision']) not in body['input']
    (out / 'request.json').write_text(json.dumps(body, indent=2) + '\n')
    first = original.events(call('initial', 'POST', '/responses', body))
    response = first[-1]['response']
    assert response['status'] == 'completed'
    echoed = response['text']['format']
    assert all(echoed.get(field) == value for field, value in FORMAT.items())
    def item(kind):
        match, = (v for v in response['output'] if v['type'] == kind)
        return match
    child, parent, result = item('code_interpreter_call'), item('program'), item('program_output')
    assert child['status'] == 'completed' and parent['call_id'] == result['call_id']
    assert not {'caller', 'call_id'}.intersection(child)
    outputs = [child['outputs'][0]['logs'], result['result'], item('message')['content'][0]['text']]
    for value in outputs:
        data = json.loads(value)
        assert data == answer and type(data['revision']) is int and type(data['primary_prefix']) is str
    route = '/responses/' + response['id']
    assert json.loads(call('stored', 'GET', route + '?include[]=code_interpreter_call.outputs')) == response
    replay = original.events(call('replay', 'GET', route + '?stream=true&include[]=code_interpreter_call.outputs&include_obfuscation=false'))
    assert replay == first
    call('foreign', 'GET', route, owner='beta', status=404)
    assert len(requests) == 5
    return dict(proof=answer, source_sha256=hashlib.sha256(source).hexdigest(), response=response['id'],
                parent=parent['call_id'], child=child['id'], container=child['container_id'],
                frames=len(first), requests=requests, generated_responses=1, format=FORMAT)


if __name__ == '__main__':
    original.driver.run = project_response
    original.driver.main()
