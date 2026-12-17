"""Replay real SDK deserialization over a local in-memory transport."""
import asyncio
import json
import sys
from urllib.parse import urlsplit, parse_qs

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0,sys.argv[1])
from tools.serve_responses import stream_client as reader

rows=json.load(sys.stdin)
report=[]
options=dict(api_key='local',base_url='https://q4t.invalid/v1',max_retries=0)


def handle(req):
    url=urlsplit(str(req.url))
    query=parse_qs(url.query)
    assert req.method=='GET' and not req.content and url.netloc=='q4t.invalid'
    assert url.path=='/v1/responses/'+row['id']
    assert set(query)<= {'beta','stream'} and len(sent)<2
    assert query.get('stream')==(['true'] if stream else None)
    sent.append([req.method,url.path,stream,req.headers.get('x-stainless-retry-count')])
    return httpx.Response(200, content=row['wire' if stream else 'raw'].encode(),
                          headers={'content-type':'text/event-stream' if stream else 'application/json'})


def outcome(resource):
    calls=reader.response_client_calls(resource,request=row['request'])
    assert len(calls)==1 and calls[0].arguments==json.loads(row['raw'])['output'][0]['arguments']
    return 'ok'


def save(mode):
    assert len(sent)==2
    report.append(dict(mode=mode,name=row['name'],sent=sent,outcomes=outcomes))


with openai.OpenAI(**options,http_client=httpx.Client(transport=httpx.MockTransport(handle))) as client:
    for row in rows:
        sent,outcomes=[],[]
        for stream in (False,True):
            try:
                if stream:
                    events=client.responses.retrieve(row['id'],stream=True)
                    item=reader.read_response_terminal(events,request=row['request'])
                else:
                    item=client.responses.retrieve(row['id'])
                outcomes.append(outcome(item))
            except reader.ResponseStreamProtocolError as ex:
                outcomes.append(str(ex))
        save('sync')


async def replay():
    global sent,outcomes,row,stream
    async with openai.AsyncOpenAI(**options,http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle))) as client:
        for row in rows:
            sent,outcomes=[],[]
            for stream in (False,True):
                try:
                    if stream:
                        events=await client.responses.retrieve(row['id'],stream=True)
                        item=await reader.read_response_terminal_async(events,request=row['request'])
                    else:
                        item=await client.responses.retrieve(row['id'])
                    outcomes.append(outcome(item))
                except reader.ResponseStreamProtocolError as ex:
                    outcomes.append(str(ex))
            save('async')


asyncio.run(replay())
print(json.dumps(dict(sdk='python-'+openai.__version__,cases=report)))
