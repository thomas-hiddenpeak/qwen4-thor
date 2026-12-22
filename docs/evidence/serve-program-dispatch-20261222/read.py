"""Read the SDK response and check the exact next write locally."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

assert __debug__
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader

plan = json.load(sys.stdin)


async def run(sync):
    def send(req):
        assert req.url.host=='q4t.invalid' and not req.url.query and req.headers['x-stainless-retry-count']=='0'
        if req.method=='GET':
            assert route=='lookup' and methods==['POST'] and req.url.path=='/v1/responses/'+rid
            methods.append('GET')
            return httpx.Response(200,json=resource)
        assert req.method=='POST' and req.url.path=='/v1/responses' and not methods
        assert json.loads(req.content)==body
        methods.append('POST')
        if route=='json':
            return httpx.Response(200,json=resource)
        frames = events if route=='sse' else events[:-1]
        wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in frames)
        return httpx.Response(200,content=wire.encode(),headers={'content-type':'text/event-stream'})

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send),trust_env=False,follow_redirects=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in plan.items():
            events = row['events']
            resource = events[-1]['response']
            rid = resource['id']
            for route in ('json','sse','lookup'):
                methods = []
                body = deepcopy(row['request'])
                if route=='json':
                    body.pop('stream')
                    body.pop('stream_options')
                options = dict(request=body,tool_history=row['history'])
                cursor = reader.ResponseStreamCursor(rid)
                source = sdk.responses.create(**body)
                if not sync:
                    source = await source
                stage = 'read'
                try:
                    if route=='json':
                        result = reader.read_response_resource(source,response_id=rid,**options)
                    else:
                        if route=='lookup':
                            options.update(retrieval_include=[],retrieve_stored=sdk.responses.with_raw_response.retrieve)
                        result = (reader.read_response_terminal(source,cursor=cursor,**options) if sync
                                  else await reader.read_response_terminal_async(source,cursor=cursor,**options))
                    assert result.id==rid and result.status==resource['status']
                    stage = 'select'
                    verify = dict(request=body,response_id=rid,tool_history=row['history'])
                    calls = reader.response_client_calls(result,**verify)
                    if result.status=='completed':
                        assert [c.call_id for c in calls]==['call_follow']
                        verify.update(confirmed_call_ids=row['confirmed'],conversation_id=row.get('conversation'))
                        stage = 'assemble'
                        rows = reader.response_tool_outputs(result,row['results'],**verify)
                        assert rows==[row['expected']]
                        stage = 'verify'
                        checked = reader.verified_response_tool_submission(
                            result,row['results'],row['submitted'],**verify)
                        assert checked==row['submitted'] and checked is not row['submitted']
                        status = 'verified'
                    else:
                        assert not calls
                        status = result.status
                except reader.ResponseStreamProtocolError as exc:
                    assert exc.response_id==rid, (name,route,exc.response_id)
                    status = stage+': '+str(exc)
                assert methods in (['POST'],['POST','GET'])
                results[name+'/'+route] = [status,cursor.terminal,cursor.sequence_number,len(methods)-1]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
