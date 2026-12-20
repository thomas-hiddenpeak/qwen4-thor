"""Official SDK transports with in-memory bodies. No networking or credentials."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
import stream_client as api
source = json.load(sys.stdin)


async def run(sync):
    sent, results = [], {}
    def handle(req):
        assert req.url.host=='q4t.invalid'
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        kind = 'text/event-stream' if stream else 'application/json'
        return httpx.Response(200,headers={'content-type':kind},content=row['raw'].encode())
    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle),trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
        max_retries=1,http_client=transport)
    try:
        for row in source['rows']:
            sent.clear()
            action, req, rid = (row[k] for k in ('action','request','id'))
            stream = action in ('stream','resume')
            cursor = None
            opts = dict(key='original',capabilities=source['capabilities'])
            name = dict(append='recover_stored_write',retrieve='retrieve_stored_response',
                        cancel='cancel_background_response',stream='recover_stored_response',
                        recover='recover_stored_response',resume='resume_stored_response')[action]
            call = getattr(api,name+('' if sync else '_async'))
            stage = 'read'
            try:
                if action=='append':
                    task = call(client,row['target'],req,stored_tool_items=row['saved'],**opts)
                else:
                    if action=='resume':
                        cursor = api.ResponseStreamCursor(rid,row['position'])
                        opts = dict(cursor=cursor)
                    elif action in ('retrieve','cancel'):
                        opts = dict(response_id=rid)
                    task = call(client,req,beta=row['beta'],**opts)
                result = task if sync else await task
                if action=='append':
                    assert result['data'][0]['id']==rid
                else:
                    assert result.id==rid and result.status=='completed'
                    if 'results' in row:
                        stage='assemble'
                        assert api.response_tool_outputs(result,row['results'],request=req,response_id=rid)==row['items']
                    elif row['structured']:
                        assert api.response_structured_text(result,request=req)=='{"n":42}'
                    else:
                        assert result.output[0].content[0].text.strip()=='42'
                stage = 'ok'
            except api.ResponseStreamProtocolError:
                pass
            assert len(sent)==1 and client.max_retries==1
            results[row['name']] = [stage, sent[0], cursor.sequence_number if cursor else None,
                                    cursor.terminal if cursor else None]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
