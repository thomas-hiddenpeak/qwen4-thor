"""A 401 must not cause another business request, even after SDK token refresh."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import patch
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/serve_responses'))
import write_client as api

TARGET = '/v1/batches/batch_fixture/cancel'


async def probe(sync):
    sent = []

    def handle(request):
        assert request.url.host == 'q4t.invalid'
        sent.append([request.method, request.url.path, request.headers['x-stainless-retry-count']])
        return httpx.Response(401, json={'error': {'message': 'fixture'}})

    options = dict(api_key='fixture')
    results = {}
    for identity in ('key', 'workload'):
        if identity == 'workload':
            if openai.__version__ == '2.8.1':
                break
            from openai.auth._workload import WorkloadIdentityAuth
            options = dict(api_key=None, workload_identity={
                'client_id': 'fixture', 'identity_provider_id': 'fixture', 'service_account_id': 'fixture',
                'provider': {'token_type': 'jwt', 'get_token': lambda: 'fixture'}})
        transport = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            **options, http_client=transport, base_url='https://q4t.invalid/v1', max_retries=2)

        async def exercise():
            for method in ('GET', 'POST'):
                sent.clear()
                try:
                    if method == 'GET':
                        call = api.read_cancellation_status if sync else api.read_cancellation_status_async
                        reply = call(client, TARGET)
                    else:
                        reply = api.single_write_client(client).batches.cancel('batch_fixture')
                    if not sync:
                        await reply
                    raise AssertionError('Expected 401')
                except openai.APIStatusError as exc:
                    assert exc.status_code == 401
                assert client.max_retries == 2
                results[identity + '/' + method] = sent.copy()

        try:
            if identity == 'workload':
                with patch.object(WorkloadIdentityAuth, '_fetch_token_from_exchange',
                                  return_value={'access_token': 'fixture', 'expires_in': 3600}):
                    await exercise()
            else:
                await exercise()
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(sync=asyncio.run(probe(True)), async_=asyncio.run(probe(False)))))
