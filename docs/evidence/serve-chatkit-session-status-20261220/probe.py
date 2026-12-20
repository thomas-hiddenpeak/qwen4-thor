"""Use each installed Python SDK with an in-memory grant response."""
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
rows = json.load(sys.stdin)


async def run(sync):
    results, sent = {}, []

    def receive(request):
        assert request.url.host == 'q4t.invalid'
        sent.append([request.method, request.url.raw_path.decode(), request.headers.get('x-stainless-retry-count'),
                     request.headers.get('openai-beta'), request.content.decode()])
        if not row['code']:
            raise httpx.ReadError('Lost reply', request=request)
        return httpx.Response(row['code'], stream=httpx.ByteStream(row['raw'].encode()),
                              headers={'content-type':'application/json', 'x-should-retry':'true', **row['headers']})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(receive), follow_redirects=True, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=2)
    try:
        for row in rows:
            sent.clear()
            original = deepcopy(row['spec'])
            try:
                call = api.read_chatkit_session_status if sync else api.read_chatkit_session_status_async
                reply = call(client, original['id'], expires_at=original['expires_at'], capabilities=row['caps'])
                current = reply if sync else await reply
                assert current == json.loads(row['raw'])
                verdict = current['status']
            except openai.APIStatusError as exc:
                verdict = str(exc.status_code)
            except openai.APIConnectionError:
                verdict = 'lost'
            except ValueError:
                verdict = 'reject' if sent else 'blocked'
            assert original == row['spec'] and client.max_retries == 2 and transport.follow_redirects
            results[row['name']] = [verdict, sent.copy()]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await run(True), async_=await run(False))))


asyncio.run(main())
