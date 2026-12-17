"""Replay native projections over a Python SDK in-memory transport."""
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
    assert request.method=='POST' and request.url.host=='q4t.invalid'
    assert request.url.raw_path.decode()=='/gateway'+row['target']
    assert request.headers['x-stainless-retry-count']=='0'
    assert request.headers['idempotency-key']=='probe'
    assert json.loads(request.content)==dict(row['request'], q4t_replay_only=True)
    sent.append('0')
    return httpx.Response(row['status'], json=row['reply'])


async def check(client, mode):
    global row
    for row in fixture['rows']:
        sent.clear()
        args = client, row['target'], row['request']
        options = dict(key='probe', capabilities=fixture['capabilities'])
        try:
            result = (reader.recover_stored_write(*args, **options) if mode=='sync'
                      else await reader.recover_stored_write_async(*args, **options))
            assert result==row['reply']
            status, param = 200, None
        except openai.APIStatusError as exc:
            assert exc.code=='invalid_request'
            status, param = exc.status_code, exc.param
        assert sent==['0'] and (status, param)==(row['status'], row['param'])
        results.append([row['name'], mode, status, param, sent.copy()])


async def main():
    options = dict(api_key='fixture', max_retries=2, base_url='https://q4t.invalid/gateway/v1')
    with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send)), **options) as client:
        await check(client, 'sync')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(send)),
                                 **options) as client:
        await check(client, 'async')
    print(json.dumps({'python-'+openai.__version__:results}))


asyncio.run(main())
