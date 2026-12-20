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
from write_client import read_container_visibility, read_container_visibility_async

cases = json.load(sys.stdin)


async def run(sync):
    trace, results = [], {}

    def handle(request):
        assert request.url.host == 'q4t.invalid'
        assert request.headers['authorization'] == 'Bearer fixture'
        trace.append([request.method, request.url.path, sorted(request.url.params.multi_items()),
                      request.headers['x-stainless-retry-count']])
        assert not request.content and 'idempotency-key' not in request.headers
        code, body, headers = row['plan'][len(trace)-1]
        if code == 0:
            raise httpx.ReadError('Lost response', request=request)
        return httpx.Response(code, headers={'content-type': 'application/json',
                              'x-should-retry': 'true', **headers},
                              stream=httpx.ByteStream(body.encode()))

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
                    call = read_container_visibility if sync else read_container_visibility_async
                    try:
                        reply = call(client, row['key'], max_pages=row['budget'])
                        outcome = reply if sync else await reply
                    except openai.APIStatusError as exc:
                        outcome = str(exc.status_code)
                    except openai.APIConnectionError:
                        outcome = 'lost'
                    except ValueError:
                        outcome = 'reject'
                    assert client.max_retries == 2 and transport.follow_redirects
                    results[mode+'/'+row['name']] = dict(trace=trace.copy(), outcome=outcome)
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
