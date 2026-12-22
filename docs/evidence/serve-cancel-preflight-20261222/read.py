"""Exercise synchronous and asynchronous SDK cancellation over an isolated transport."""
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

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)


async def run(sync):
    def send(req):
        calls.append(req.method)
        assert req.url.host=='q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        assert list(req.url.params.multi_items())==([('beta','true')] if row['beta'] else [])
        assert not req.content
        assert req.url.path=='/v1/responses/'+rid+('/cancel' if post else '')
        assert req.method==('POST' if post else 'GET')
        if post and row['lost']:
            raise httpx.ReadError('simulated receipt loss',request=req)
        return httpx.Response(200,json=row['post' if post else 'stored'])

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=2)
    suffix = '' if sync else '_async'
    results = {}
    try:
        for name,row in cases.items():
            original = deepcopy(row)
            rid,calls = row['id'],[]
            params = dict(beta=row['beta'],response_id=rid,tool_history=row['history'],
                          mcp_approval_requests=row['approvals'])
            observations = []
            for post in (True,False):
                method = 'cancel_background_response' if post else 'retrieve_stored_response'
                try:
                    reply = getattr(reader,method+suffix)(sdk,row['body'],**params)
                    result = reply if sync else await reply
                except reader.ResponseStreamProtocolError as exc:
                    assert exc.response_id==rid
                    observations.append(str(exc))
                except openai.APIConnectionError:
                    assert post and row['lost']
                    observations.append('lost')
                else:
                    data = result if isinstance(result,dict) else vars(result)
                    assert data['id']==rid and data['status']==row['stored']['status']
                    observations.append(data['status'])
                    break
                # Only the application decides to follow a lost or invalid receipt.
                if calls!=['POST']:
                    break
            assert original==row
            results[name] = [calls,observations]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
