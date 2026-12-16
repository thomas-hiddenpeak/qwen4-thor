"""Read a recorded POST, replayed SSE or same-ID lookup using a pinned SDK."""
import importlib.util
import json
from pathlib import Path
import sys

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

path = Path(sys.argv[1]) / 'stream_client.py'
spec = importlib.util.spec_from_file_location('reader', path)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


def dispatch(request):
    assert request.url.host=='q4t.invalid' and request.method=='GET'
    assert request.url.path=='/v1/responses/'+row['id']
    stream=request.url.params.get('stream')=='true'
    prefix=row['initial'] and not calls
    start=None if prefix or not stream else row['start']
    assert request.url.params.get('starting_after')==(str(start) if start is not None else None)
    calls.append(stream)
    raw=row['prefix' if prefix else 'stream' if stream else 'raw']
    return httpx.Response(200,content=raw.encode(),headers={
        'content-type':'text/event-stream' if stream else 'application/json'})


result={}
with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=0,
                  http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for name,row in json.load(sys.stdin).items():
        calls=[]
        rid=row['id']
        cursor=client.ResponseStreamCursor(rid,None if row['initial'] else row['start'])
        if row['initial']:
            with sdk.responses.retrieve(rid,stream=True) as events:
                try:
                    client.read_response_terminal(events,cursor=cursor,request=row['initial'])
                    raise AssertionError('Unexpected terminal')
                except client.ResponseStreamProtocolError as e:
                    assert e.response_id==rid and cursor.sequence_number==1 and 'before a terminal' in str(e)
        try:
            request=dict(extra_body=row['request'])
            if row['mode']=='stored':
                item=client.read_response_resource(sdk.responses.retrieve(rid),request=request)
            else:
                options={} if row['start'] is None else dict(starting_after=row['start'])
                with sdk.responses.retrieve(rid,stream=True,**options) as events:
                    item=client.read_response_terminal(events,request=request,cursor=cursor,
                                                       retrieve_stored=sdk.responses.retrieve)
            assert item.id==rid and item.status=='completed'
            if name=='resume-release-direct':assert item.output[-1].call_id=='call_direct'
            passed=True
        except client.ResponseStreamProtocolError as e:
            assert e.response_id==rid and 'tool' in str(e).lower(),(name,e)
            passed=False
        assert calls=={'stored':[False],'stream':[True],'lookup':[True,False],'resume':[True,True]}[row['mode']]
        result[name]=[passed,cursor.sequence_number]
print(json.dumps(dict(sdk='python-'+openai.__version__,result=result)))
