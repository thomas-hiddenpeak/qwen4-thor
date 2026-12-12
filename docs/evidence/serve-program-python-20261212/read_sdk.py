"""Use the pinned official Python SDK to read the original Responses resource and journal."""
import gzip
import json
from pathlib import Path
import sys
import importlib
import openai

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])

root=Path(sys.argv[1])
stored=gzip.decompress((root/'stored.wire.gz').read_bytes())
stream=gzip.decompress((root/'replay.wire.gz').read_bytes())
expected=json.loads(stored)
def send(request):
    assert request.method=='GET' and request.url.path.endswith('/responses/'+expected['id'])
    streaming=request.url.params.get('stream')=='true'
    return httpx.Response(200,headers={'content-type':'text/event-stream' if streaming else 'application/json'},
                          content=stream if streaming else stored)
with openai.OpenAI(api_key='fixture',base_url='https://fixture.invalid/v1',
        http_client=httpx.Client(transport=httpx.MockTransport(send),trust_env=False)) as sdk:
    response=sdk.responses.retrieve(expected['id'],include=['code_interpreter_call.outputs'])
    log=list(sdk.responses.retrieve(expected['id'],stream=True,include=['code_interpreter_call.outputs']))
item,=[v for v in response.output if v.type=='code_interpreter_call']
program,=[v for v in response.output if v.type=='program']
result,=[v for v in response.output if v.type=='program_output']
assert item.__class__.__name__!='dict' and item.outputs[0].logs.strip()==result.result
assert result.call_id==program.call_id and not {'caller','call_id'}.intersection(item.model_dump(exclude_unset=True))
assert [e.sequence_number for e in log]==list(range(len(log)))
assert log[-1].type=='response.completed' and log[-1].response.id==response.id
print(json.dumps(dict(version=openai.__version__,id=response.id,child=item.id,container=item.container_id,
                      answer=result.result,frames=len(log),parsed_type=item.__class__.__name__)))
