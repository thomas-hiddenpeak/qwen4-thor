"""Exercise synchronous and asynchronous JSON lookup over an isolated transport."""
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


CAPS = dict(responses=dict(creation_receipt=dict(
    header='Idempotency-Key', requires_store=True, lookup_field='q4t_replay_only',
    lookup_value=True, recovery='retrieve_original_resource_or_stream',
    missing_receipt='stored_write_outcome_unknown')))


async def run(sync):
    def send(req):
        calls.append(req.method)
        assert req.url.host=='q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        assert list(req.url.params.multi_items())==([('beta','true')] if row['beta'] else [])
        if row['lookup']:
            assert req.method=='POST' and req.url.path=='/v1/responses'
            assert req.headers['idempotency-key']=='saved' and json.loads(req.content)==dict(
                original['body'],q4t_replay_only=True)
        else:
            assert req.method=='GET' and req.url.path=='/v1/responses/'+row['id']
            assert not req.content and 'idempotency-key' not in req.headers
        return httpx.Response(200,json=row['stored'])

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=2)
    suffix = '' if sync else '_async'
    results = {}
    try:
        for name,row in cases.items():
            original = deepcopy(row)
            calls = []
            params = dict(beta=row['beta'],tool_history=row['history'],mcp_approval_requests=row['approvals'])
            if row['lookup']:
                params.update(key='saved',capabilities=CAPS)
                method = 'recover_stored_response'
            else:
                params.update(response_id=row['id'])
                method = 'retrieve_stored_response'
            try:
                reply = getattr(reader,method+suffix)(sdk,row['body'],**params)
                result = reply if sync else await reply
            except reader.ResponsePending as exc:
                outcome = [exc.status,exc.response_id]
            except reader.ResponseStreamProtocolError as exc:
                outcome = [str(exc),exc.response_id]
            else:
                data = result if isinstance(result,dict) else vars(result)
                assert data['status'] in ('completed','cancelled')
                outcome = [data['status'],data['id']]
            assert original==row
            results[name] = [calls,outcome]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
