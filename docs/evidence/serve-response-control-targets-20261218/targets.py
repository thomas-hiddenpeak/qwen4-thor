"""Observe raw SDK requests through a closed transport. No endpoint is used."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
import stream_client as reader

fixture = json.load(sys.stdin)
sent, results = [], []


def send(request):
    assert request.url.host == 'q4t.invalid'
    assert request.headers['x-stainless-retry-count'] == '0'
    name = row['name']
    if name in ('recover', 'stream'):
        assert request.headers['idempotency-key']=='test-recovery'
        assert json.loads(request.content)==dict(row['body'], q4t_replay_only=True)
    else:
        assert not request.content
    sent.append([request.method, request.url.raw_path.decode(), request.url.fragment])
    assert len(sent)==1
    mime = 'text/event-stream' if name=='stream' else 'application/json'
    return httpx.Response(200, content=row['raw'].encode(), headers={'content-type': mime})


async def check(client, mode, config):
    global row
    for row in fixture['rows']:
        name = row['name']
        sent.clear()
        if name in ('recover', 'stream'):
            func = 'recover_stored_response'
            options = dict(key='test-recovery', capabilities=fixture['capabilities'])
        else:
            func = 'cancel_background_response' if name=='cancel' else 'retrieve_stored_response'
            options = dict(response_id=row['response_id'])
            if name=='project':
                options['retrieval_include']=['file_search_call.results', 'web_search_call.results']
        try:
            call = getattr(reader, func+('_async' if mode=='async' else ''))
            result = call(client, row['body'], **options)
            if mode=='async':
                result = await result
            assert result.id==row['response_id'] and result.output_text.strip()=='42'
            outcome = result.status
        except reader.ResponseStreamProtocolError:
            outcome = 'rejected'
        assert client.max_retries == 2
        results.append([mode, config, name, outcome, sent.copy()])


async def main():
    for config in ('clean', 'defaults', 'base_query', 'fragment', 'transport'):
        base = 'https://q4t.invalid/gateway/v1'+{'base_query':'?extra=1', 'fragment':'#x'}.get(config, '')
        args = dict(api_key='fixture', max_retries=2, base_url=base,
                    default_query={'include[]':'reasoning.encrypted_content'} if config=='defaults' else {})
        params = {'extra':'1'} if config=='transport' else {}
        with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send), params=params),
                           **args) as client:
            await check(client, 'sync', config)
        async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(send),
                                                                    params=params), **args) as client:
            await check(client, 'async', config)
    print(json.dumps({'python-'+openai.__version__:results}))


asyncio.run(main())
