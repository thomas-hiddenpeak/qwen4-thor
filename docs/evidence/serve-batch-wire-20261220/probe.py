"""Inspect each call at the in-memory transport boundary on both Python clients."""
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

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import write_client as api
fixture = json.load(sys.stdin)


async def exercise(sync):
    sent, results = [], {}

    def dispatch(req):
        assert req.url.host == 'q4t.invalid'
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('idempotency-key'), json.loads(req.content) if req.content else None,
                     req.headers.get('openai-beta')])
        payload = row['raw'].encode().replace(b'@bad@', b'\xff')
        return httpx.Response(row['code'], stream=httpx.ByteStream(payload), headers={
            'content-type':'application/json', 'x-should-retry':'true', **row['headers']})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(dispatch), follow_redirects=True, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=2)
    try:
        for row in fixture['rows']:
            sent.clear()
            original = deepcopy(row['request'])
            try:
                if row['action'] == 'activity':
                    call = api.read_vector_activity if sync else api.read_vector_activity_async
                    reply = call(client, row['target'])
                elif row['action'] == 'cancel':
                    call = api.read_cancellation_status if sync else api.read_cancellation_status_async
                    reply = call(client, row['target'])
                else:
                    call = api.recover_batch_write if sync else api.recover_batch_write_async
                    reply = call(client, original, key=fixture['key'], capabilities=fixture['capabilities'])
                value = reply if sync else await reply
                if row['result'] == 'ok':
                    if original:
                        assert value == row['reply']
                    else:
                        assert value['id'] == row['reply']['id'] and value['status'] == row['reply']['status']
                verdict = 'ok'
            except openai.APIStatusError as exc:
                assert exc.response.json()['error']['code'] == 'observe'
                verdict = str(exc.status_code)
            except ValueError:
                verdict = 'reject'
            assert original == row['request'] and client.max_retries == 2 and transport.follow_redirects
            assert len(sent) == 1
            results[row['name']] = [sent[0], verdict]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await exercise(True), async_=await exercise(False))))


asyncio.run(main())
