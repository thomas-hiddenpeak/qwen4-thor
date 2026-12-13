"""Run a frozen namespaced tool request, execute the real project reader and consume its typed SSE return."""
import gzip
import hashlib
from importlib import import_module, util
import json
from pathlib import Path
import ssl
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / 'docs/MODEL.md'
FIXTURE = HERE.parent / 'serve-programmatic-business-20261113/original.tar.gz'
READER = 'tools/serve_responses/program_client.py'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def events(wire):
    return [json.loads(line[5:]) for line in wire.splitlines() if line.startswith('data: {')]


def check_http(wire, row):
    first = json.loads(wire['dispatch']['body'])
    parent, child = first['output']
    assert parent['type'] == 'program' and parent['call_id'] == row['parent']
    assert child['type'] == 'function_call' and child['call_id'] == row['child']
    assert child['caller'] == {'type':'program','caller_id':row['parent']} and child['namespace']=='project'
    assert child['name']=='read_project_record'
    assert json.loads(child['arguments']) == {'path':'docs/MODEL.md','start_line':1,'line_count':3}
    submitted = wire['answer']['request']
    assert submitted['previous_response_id'] == first['id']
    output, = submitted['input']
    assert output['type'] == 'function_call_output' and output['caller'] == child['caller']
    assert output.get('call_id') is None
    assert ('call_id' in output) == (row['official_python'] == '2.33.0')
    source = json.loads(output['output'])['source']
    assert source['sha256'] == sha(SOURCE) and source['citation'] == '[docs/MODEL.md:L1-L3]'
    frames = events(wire['answer']['body'])
    assert frames[-1]['type']==row['final_event']=='response.completed' and len(frames)==row['events']
    answer = frames[-1]['response']
    saved = json.loads(wire['saved']['body'])
    assert saved['id']==row['id']==answer['id'] and saved['status']==answer['status']=='completed'
    for value in (answer,saved):
        result, message = value['output']
        assert result['type']=='program_output' and result['call_id']==row['parent']
        assert result['status']=='completed'
        returned=json.loads(result['result'])
        assert returned['ok'] and returned['source']['sha256']==row['source_sha256']==sha(SOURCE)
        assert returned['source']['citation']==row['citation']=='[docs/MODEL.md:L1-L3]'
        assert 'Qwen3.8-Flash-Next' in returned['source']['text']
        text=json.loads(message['content'][0]['text'])
        assert text['title']==row['answer'] and 'Qwen3.8-Flash-Next' in text['title']
        assert text['citation']==row['citation']
    assert wire['foreign']['status']==row['foreign_status']==404
    assert set(wire)=={'dispatch','answer','saved','foreign'} and row['requests']==4 and row['model_requests']==2
    assert row['stored_matches'] and row['reason']=='completed'


def exercise(args):
    import openai
    httpx=import_module(openai.DefaultHttpxClient.__base__.__module__)
    sys.path.insert(0,str(ROOT))
    from tools.examples.project_records import ProjectRecords
    reader=Path(args['reader'])
    spec=util.spec_from_file_location('qualified_program_client',reader)
    mod=util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
    stream = reader.with_name('stream_client.py')
    spec = util.spec_from_file_location('qualified_responses', stream)
    client_reader = util.module_from_spec(spec)
    spec.loader.exec_module(client_reader)
    output=Path(args['output'])
    with tarfile.open(FIXTURE) as archive:
        dispatch=json.load(archive.extractfile('function.request.json'))['request']
        follow=json.load(archive.extractfile('function-answer.request.json'))['request']
    dispatch['model']=follow['model']=args['model']
    follow.update(stream=True,stream_options={'include_obfuscation':False})
    wire={};pending='dispatch'
    def observe(response):
        raw=response.read()
        assert len(raw) < 8<<20 and not any(value.encode() in raw for value in args['keys'].values())
        assert pending not in wire
        wire[pending]={'status':response.status_code,'method':response.request.method,
                       'path':response.request.url.raw_path.decode(),'body':raw.decode()}
        if pending in ('dispatch', 'answer'):
            wire[pending]['request'] = json.loads(response.request.content)
        (output/(pending+'.wire.gz')).write_bytes(gzip.compress(raw,mtime=0))
    settings={'base_url':args['url'],'timeout':120.,'max_retries':0,'_strict_response_validation':True}
    def client(owner):
        verify=ssl.create_default_context(cafile=args['certificate']) if args['certificate'] else True
        return openai.OpenAI(api_key=args['keys'][owner],http_client=httpx.Client(verify=verify,trust_env=False,
                            event_hooks={'response':[observe]}),**settings)
    def create(c,body):
        direct=('model','input','stream')
        return c.responses.with_raw_response.create(**{k:body[k] for k in direct},
            extra_body={k:v for k,v in body.items() if k not in direct})
    with client('alpha') as owner:
        first=create(owner,dispatch).parse(to=mod.ProgramResponse)
        assert first.to_dict()==json.loads(wire['dispatch']['body'])
        assert client_reader.read_response_resource(first, request=dispatch) is first
        parent,child=first.output
        assert child.namespace=='project' and child.caller.caller_id==parent.call_id
        namespace,=[t for t in first.tools if t.type=='namespace']
        assert namespace.tools[0].allowed_callers==['programmatic'] and namespace.tools[0].output_schema['required']==['ok','source']
        assert child.name=='read_project_record'
        args_read=json.loads(child.arguments)
        assert args_read=={'path':'docs/MODEL.md','start_line':1,'line_count':3}
        record=ProjectRecords(ROOT).read(args_read)
        assert record['ok'] and record['source']['sha256']==sha(SOURCE)
        follow['previous_response_id']=first.id
        follow['input']=[dict(type='function_call_output',caller=child.caller.to_dict(),
                              output=json.dumps(record,ensure_ascii=False))]
        if openai.__version__ == '2.33.0':
            follow['input'][0]['call_id'] = None
        pending='answer'
        with create(owner,follow).parse(to=openai.Stream[mod.ProgramStreamEvent]) as stream:
            typed = list(stream)
            cursor = client_reader.ResponseStreamCursor()
            terminal = client_reader.read_response_terminal(typed, request=follow, cursor=cursor)
            assert terminal is typed[-1].response and cursor.sequence_number == len(typed) - 1
            parsed=[item.to_dict() for item in typed]
        assert parsed==events(wire['answer']['body']) and parsed[-1]['type']=='response.completed'
        answer=parsed[-1]['response']
        pending='saved'
        saved=owner.responses.with_raw_response.retrieve(answer['id']).parse(to=mod.ProgramResponse)
        assert client_reader.read_response_resource(saved, request=follow, response_id=terminal.id) is saved
        assert saved.to_dict()==json.loads(wire['saved']['body']) and saved.id==answer['id']
    pending='foreign'
    with client('beta') as other:
        try:other.responses.retrieve(answer['id'])
        except openai.NotFoundError as error:assert error.status_code==404
        else:raise AssertionError('foreign response was disclosed')
    row=dict(id=answer['id'],parent=parent.call_id,child=child.call_id,answer=json.loads(answer['output'][-1]['content'][0]['text'])['title'],
             source_sha256=sha(SOURCE),citation=record['source']['citation'],model_requests=2,requests=4,
             events=len(parsed),final_event=parsed[-1]['type'],reason=answer['status'],stored_matches=True,
             foreign_status=wire['foreign']['status'],capacity=args['capacity'],official_python=openai.__version__,
             reader_sha256=sha(reader),stream_reader_sha256=sha(reader.with_name("stream_client.py")),transport='https' if args['certificate'] else 'http')
    (output/'http.json.gz').write_bytes(gzip.compress(json.dumps(wire,separators=(',',':')).encode(),mtime=0))
    check_http(wire,row)
    print(json.dumps(row))


def run(port, certificate, keys, model, capacity, output, *, role, distribution):
    sdks=json.loads((ROOT/'build/stored-tool-wire/sdk-plan.json').read_bytes())['sdks']
    version='2.8.1' if role=='primary' else '2.33.0'
    params=dict(url=('https' if certificate else 'http')+f'://127.0.0.1:{port}/v1',keys=keys,model=model,
                reader=str(distribution/READER),capacity=capacity,output=str(output),
                certificate=str(certificate) if certificate else None)
    result=subprocess.run([sdks['python-'+version],'-IBWignore',str(Path(__file__).resolve())],
                          input=json.dumps(params).encode(),capture_output=True,timeout=245)
    if result.returncode:
        (output/'sdk-error.log').write_bytes(result.stderr)
        raise RuntimeError('Strict SDK request or business validation failed. See sdk-error.log')
    row=json.loads(result.stdout)
    assert row['official_python']==version and row['reader_sha256']==sha(ROOT/READER)
    return row


if __name__=='__main__':
    exercise(json.load(sys.stdin))

