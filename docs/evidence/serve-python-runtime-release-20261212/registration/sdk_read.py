"""Read a sealed service's original JSON and SSE using its packaged Python types."""
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import openai
from pydantic import TypeAdapter, ValidationError


def main(capture, module):
    wire = json.loads(gzip.decompress(capture.read_bytes()))
    expected = json.loads(wire['stored'])
    frames = [json.loads(line[6:]) for line in wire['replay'].splitlines()
              if line.startswith('data: ')]
    spec = importlib.util.spec_from_file_location('issued_program_types', module)
    types = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = types
    spec.loader.exec_module(types)
    transport = __import__(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
    observed = []

    def send(request):
        assert request.method == 'GET' and request.url.path == '/v1/responses/' + expected['id']
        assert request.url.params.get_list('include[]') == ['code_interpreter_call.outputs']
        stream = request.url.params.get('stream') == 'true'
        key = 'replay' if stream else 'stored'
        observed.append(key)
        return transport.Response(200, headers={'content-type': 'text/event-stream' if stream else 'application/json'},
                                  content=wire[key].encode())

    with openai.OpenAI(api_key='offline', base_url='https://fixture.invalid/v1', max_retries=0,
                       http_client=transport.Client(transport=transport.MockTransport(send), trust_env=False)) as sdk:
        options = dict(include=['code_interpreter_call.outputs'])
        response = sdk.responses.retrieve(expected['id'], **options)
        journal = list(sdk.responses.retrieve(expected['id'], stream=True, **options))
    assert observed == ['stored', 'replay']
    assert [(item.sequence_number, item.type) for item in journal] == [(i, item['type']) for i,item in enumerate(frames)]
    assert journal[-1].type == 'response.completed' and journal[-1].response.id == response.id == expected['id']
    strict = TypeAdapter(types.ProgramResponse)
    checked = strict.validate_json(wire['stored'], strict=True)
    frame_type = TypeAdapter(types.ProgramStreamEvent)
    for i, item in enumerate(frames):
        parsed = frame_type.validate_json(json.dumps(item), strict=True)
        assert parsed.sequence_number == i and parsed.type == item['type']
    proof = {'revision': 768, 'primary_prefix': 'bbe67066350a'}
    for obj in (response, checked, journal[-1].response):
        child, = [item for item in obj.output if item.type == 'code_interpreter_call']
        parent, = [item for item in obj.output if item.type == 'program']
        result, = [item for item in obj.output if item.type == 'program_output']
        message, = [item for item in obj.output if item.type == 'message']
        assert child.status == result.status == 'completed' and parent.call_id == result.call_id
        assert all(json.loads(value) == proof for value in (message.content[0].text, child.outputs[0].logs, result.result))
    malformed = json.loads(wire['stored'])
    outcome, = [item for item in malformed['output'] if item['type'] == 'program_output']
    del outcome['call_id']
    try:
        strict.validate_json(json.dumps(malformed), strict=True)
    except ValidationError:
        pass
    else:
        raise AssertionError('Accepted program result without its parent ID')
    print(json.dumps(dict(version=openai.__version__, id=response.id, child=child.id, parent=parent.call_id,
                          frames=len(frames), proof=proof, rejected_missing_parent=True,
                          wire_sha256=hashlib.sha256(capture.read_bytes()).hexdigest(),
                          packaged_reader_sha256=hashlib.sha256(module.read_bytes()).hexdigest())))


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
