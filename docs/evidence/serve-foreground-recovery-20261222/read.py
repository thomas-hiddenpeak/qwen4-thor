"""Use the packaged raw accessors with the two supported Python client styles."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith("2."):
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
        stream = mode != 'get' and not calls
        params = [('include[]',row['include'][0])]
        if stream:
            params.append(('stream','true'))
        if beta:
            params.append(('beta','true'))
        if row['after'] is not None:
            params.append(('starting_after',str(row['after'])))
        assert sorted(req.url.params.multi_items()) == sorted(params)
        assert req.headers['x-stainless-retry-count'] == '0'
        calls.append(stream)
        return httpx.Response(200, content=row['wire' if stream else 'saved'].encode(),
                              headers={'content-type':'text/event-stream' if stream else 'application/json'})

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(get),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
                                                          http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in cases.items():
            rid, mode, beta, body = row['id'],row['mode'],row['beta'],row['body']
            calls = []
            cursor = reader.ResponseStreamCursor(rid,row['after'])
            params = dict(beta=beta,retrieval_include=row['include'])
            fetch = reader.retrieve_stored_response if sync else reader.retrieve_stored_response_async
            resume = reader.resume_stored_response if sync else reader.resume_stored_response_async
            try:
                if mode in ('lookup','live','prefix'):
                    source = sdk.responses.retrieve(rid,stream=True,include=row['include'],
                                                     extra_query={'beta':'true'} if beta else {})
                    check = dict(cursor=cursor,request=body,retrieval_include=row['include'],
                                 retrieve_stored=lambda x: sdk.responses.retrieve(
                                     x,include=row['include'],extra_query={'beta':'true'} if beta else {}))
                    if sync:
                        with source:
                            result = reader.read_response_terminal(source,**check)
                    else:
                        async with await source as parts:
                            result = await reader.read_response_terminal_async(parts,**check)
                else:
                    reply = (fetch(sdk,body,response_id=rid,**params) if mode=='get' else
                             resume(sdk,body,cursor=cursor,**params))
                    result = reply if sync else await reply
                assert result.id == rid and result.status == 'completed'
                assert len(result.output) == 1 and result.output[0].content[0].text == '42'
                assert reader.response_client_calls(result, request=body, retrieval_include=row['include']) == []
                outcome = 'delivered'
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid, (name,str(exc))
                outcome = str(exc)
            assert calls in ([[True],[True,False]] if mode in ('prefix','lookup') else
                             [[False]] if mode == 'get' else [[True]])
            results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
