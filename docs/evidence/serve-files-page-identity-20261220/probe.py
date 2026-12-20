"""Exercise native SDK auth and list logic over an in-memory transport."""
import asyncio
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from unittest.mock import patch

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path[:0] = [str(Path(sys.argv[1]).resolve()), str(Path(__file__).resolve().parents[3])]
from files_client import iter_file_pages, iter_file_pages_async

cases = json.load(sys.stdin)


async def run(sync):
    trace, results = [], {}

    def handle(request):
        assert request.url.host == 'q4t.invalid'
        assert request.headers['authorization'] == 'Bearer fixture'
        trace.append([request.method, request.url.path, sorted(request.url.params.multi_items()),
                      request.headers['x-stainless-retry-count']])
        code, body = row['plan'][min(len(trace), len(row['plan']))-1]
        if code == 401:
            return httpx.Response(code, json={'error':dict(message='denial-'+str(len(trace)))})
        return httpx.Response(code, headers={'content-type':'application/json'},
                              stream=httpx.ByteStream(body.encode()))

    def delivered(page):
        seen.append(page['last_id'])
        if page['has_more']:
            page['last_id'] = 'edited'

    for mode in ('key', 'workload'):
        auth, exchange = dict(api_key='fixture'), nullcontext()
        if mode == 'workload':
            if openai.__version__ == '2.8.1':
                continue
            from openai.auth._workload import WorkloadIdentityAuth
            auth = dict(api_key=None, workload_identity=dict(
                client_id='fixture', identity_provider_id='fixture', service_account_id='fixture',
                provider=dict(token_type='jwt', get_token=lambda:'fixture')))
            exchange = patch.object(WorkloadIdentityAuth, '_fetch_token_from_exchange',
                                    return_value={'access_token':'fixture','expires_in':3600})
        transport = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            **auth, base_url='https://q4t.invalid/v1', http_client=transport, max_retries=2)
        try:
            with exchange:
                for row in cases:
                    trace.clear()
                    seen = []
                    outcome = 'done'
                    try:
                        if sync:
                            for page in iter_file_pages(client, **row['query']):
                                delivered(page)
                        else:
                            async for page in iter_file_pages_async(client, **row['query']):
                                delivered(page)
                    except openai.APIStatusError as exc:
                        assert exc.status_code == 401
                        outcome = exc.body['message']
                    except ValueError:
                        outcome = 'rejected'
                    assert client.max_retries == 2 and transport.follow_redirects
                    results[mode+'/'+row['name']] = dict(trace=trace.copy(), seen=seen, outcome=outcome)
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
