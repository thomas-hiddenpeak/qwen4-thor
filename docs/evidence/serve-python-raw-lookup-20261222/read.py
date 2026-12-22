"""Return a typed response or the SDK's buffered wrapper without another GET."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)


async def run(sync):
    def get(req):
        assert req.method == 'GET' and req.url.host == 'q4t.invalid'
        assert req.url.path == '/v1/responses/'+rid
        params = [('include[]',v) for v in row['include']]
        stream = not calls
        if stream:
            params.append(('stream','true'))
        if row['beta']:
            params.append(('beta','true'))
        assert sorted(req.url.params.multi_items()) == sorted(params)
        assert req.headers['x-stainless-retry-count'] == '0'
        calls.append(stream)
        media = 'text/event-stream' if stream else row.get('media','application/json')
        return httpx.Response(200 if stream else row.get('status',200),
                              content=row['wire' if stream else 'saved'].encode(),
                              headers={'content-type':media,'x-request-id':'req_stream' if stream else 'req_saved'})

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(get),trust_env=False,follow_redirects=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
                                                          http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in cases.items():
            rid, body = row['id'],row['body']
            calls = []
            cursor = reader.ResponseStreamCursor(rid)
            query = dict(include=row['include'],extra_query={'beta':'true'} if row['beta'] else {})
            api = sdk.responses.with_raw_response if row['raw'] else sdk.responses
            request_id = None
            try:
                source = sdk.responses.retrieve(rid,stream=True,**query)
                options = dict(cursor=cursor,request=body,retrieval_include=row['include'],
                               retrieve_stored=lambda x:api.retrieve(x,**query))
                if sync:
                    with source:
                        result = reader.read_response_terminal(source,**options)
                else:
                    async with await source as parts:
                        result = await reader.read_response_terminal_async(parts,**options)
                assert result.id == rid and result.status == 'completed' and len(result.output)==1
                request_id = result._request_id
                assert request_id == 'req_saved'
                actions = reader.response_client_calls(result,request=body,retrieval_include=row['include'])
                if row['include']:
                    assert result.output[0].content[0].text == '42' and not actions
                    outcome = 'answer'
                else:
                    assert len(actions)==1 and actions[0].name == 'read_project_record'
                    assert actions[0].call_id == json.loads(row['saved'])['output'][0]['call_id']
                    outcome = 'tool'
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid, (name,str(exc))
                outcome = str(exc)
            except openai.APIStatusError as exc:
                assert exc.status_code == row['status'] and exc.request_id == 'req_saved'
                request_id,outcome = exc.request_id, str(exc.status_code)
            assert calls == [True,False] and not cursor.terminal and cursor.response_id == rid, (name,calls)
            results[name] = [calls,outcome,request_id,cursor.sequence_number]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
