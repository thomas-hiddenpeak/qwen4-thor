"""One mock transport per Python mode, with normal retries and redirects enabled upstream."""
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
prior = not hasattr(api, 'recover_upload_write')


async def run(sync):
    results, sent = {}, []

    def receive(request):
        assert request.url.host == 'q4t.invalid'
        sent.append([request.method, request.url.raw_path.decode(), request.headers.get('x-stainless-retry-count'),
                     request.headers.get('idempotency-key'), json.loads(request.content)])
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
            if prior and not row['old']:
                continue
            sent.clear()
            original = deepcopy(row['spec'])
            try:
                if prior:
                    reply = api.single_write_client(client).uploads.create(
                        **original, extra_headers={'Idempotency-Key':'create'},
                        extra_query={'q4t_replay_only':'true'})
                    current = reply if sync else await reply
                    verdict = ('cancelled' if current.id == row['target'] and current.status == 'cancelled'
                               and current.file is None else 'reject')
                else:
                    call = api.recover_upload_write if sync else api.recover_upload_write_async
                    reply = call(client, original, key='create', upload_id=row['target'], capabilities=row['caps'])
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
    print(json.dumps(dict(version=openai.__version__, prior=prior, sync=await run(True), async_=await run(False))))


asyncio.run(main())
