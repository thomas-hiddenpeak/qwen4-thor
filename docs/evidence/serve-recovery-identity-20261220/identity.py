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
import stream_client as api

cases = json.load(sys.stdin)


def issue(client, sync, case):
    action = case['action']
    if action == 'caller':
        return client.get('/responses/resp_fixture', cast_to=object)
    names = dict(recover='recover_stored_response', stream='recover_stored_response',
                 retrieve='retrieve_stored_response', resume='resume_stored_response',
                 cancel='cancel_background_response', write='recover_stored_write')
    call = getattr(api, names[action] + ('' if sync else '_async'))
    lookup = dict(key='original', capabilities=cases['capabilities'])
    body = case['body']
    if action == 'write':
        return call(client, case['path'], body, **lookup)
    opts = dict(beta=case['beta'], multi_agent=case['beta'])
    if action == 'resume':
        opts['cursor'] = api.ResponseStreamCursor('resp_fixture', 0)
    elif action in ('recover', 'stream'):
        opts.update(lookup)
    else:
        opts['response_id'] = 'resp_fixture'
    return call(client, body, **opts)


async def probe(sync):
    sent = []

    def handle(request):
        assert request.url.host == 'q4t.invalid'
        assert request.headers.get('authorization') == 'Bearer fixture'
        sent.append([request.method, request.url.raw_path.decode(), request.headers['x-stainless-retry-count'],
                     request.headers.get('openai-beta'), request.headers.get('idempotency-key'),
                     json.loads(request.content) if request.content else None])
        return httpx.Response(401, json={'error': {'message': 'attempt-' + str(len(sent))}})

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
            for case in cases['rows']:
                sent.clear()
                try:
                    reply = issue(client, sync, case)
                    if not sync:
                        await reply
                    raise AssertionError('Expected 401')
                except openai.APIStatusError as exc:
                    assert exc.status_code == 401 and exc.body['message'] == 'attempt-' + str(len(sent))
                assert client.max_retries == 2 and transport.follow_redirects
                results[identity + '/' + case['name']] = sent.copy()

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
