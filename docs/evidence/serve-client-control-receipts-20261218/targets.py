"""Observe the actual target before and after a Python SDK client is configured."""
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

fixtures = json.load(sys.stdin)
sent, result = [], []


def send(request):
    assert request.url.host == 'q4t.invalid' and request.method == 'POST'
    assert request.headers['x-stainless-retry-count'] == '0'
    assert request.headers['idempotency-key'] == row['key']
    assert json.loads(request.content) == dict(row['body'], q4t_replay_only=True)
    sent.append(request.url.raw_path.decode())
    return httpx.Response(200, json=row['reply'])


async def check(client, mode, config):
    global row
    for row in fixtures['rows']:
        args = client, row['target'], row['body']
        options = dict(key=row['key'], capabilities=fixtures['capabilities'])
        sent.clear()
        try:
            reply = (await reader.recover_stored_write_async(*args, **options) if mode == 'async' else
                     reader.recover_stored_write(*args, **options))
            assert reply == row['reply']
            outcome = 'accepted'
        except reader.ResponseStreamProtocolError:
            outcome = 'rejected'
        assert client.max_retries == 2
        result.append([mode, config, row['kind'], outcome, sent.copy()])


async def main():
    for config in ('plain', 'defaults', 'base_query'):
        base = 'https://q4t.invalid/gateway/v1' + ('?extra=1' if config == 'base_query' else '')
        options = dict(api_key='fixture', max_retries=2, base_url=base,
                       default_query={'extra': '1'} if config == 'defaults' else {})
        with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send)), **options) as client:
            await check(client, 'sync', config)
        async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(send)),
                                     **options) as client:
            await check(client, 'async', config)
    print(json.dumps({'python-'+openai.__version__: result}))


asyncio.run(main())
