"""Read only the packaged helpers in a process isolated from the source tree."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

folder = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(folder))
import stream_client
import write_client

for module in (stream_client, write_client):
    assert Path(module.__file__).parent == folder


async def exercise(fixture, sync):
    def handle(req):
        assert req.url.host == 'q4t.invalid'
        requests.append([req.method, req.url.raw_path.decode(), req.headers['idempotency-key'],
                         req.headers['x-stainless-retry-count'], json.loads(req.content)])
        if len(requests) == 1:
            raise httpx.ReadError('lost', request=req)
        assert len(requests) == 2 and requests[-1][-1].get('q4t_replay_only') is True
        mime = 'text/event-stream' if body['stream'] else 'application/json'
        return httpx.Response(200, content=case['raw'].encode(), headers={'content-type': mime})

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), follow_redirects=True, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='sample', base_url='https://q4t.invalid/v1', max_retries=2, http_client=http)
    rows = []
    try:
        for case in fixture['rows']:
            body = case['body']
            for beta in False, True:
                requests = []
                key = case['name'] + ('-beta' if beta else '-regular')
                writer = write_client.single_write_client(client)
                headers = {'Idempotency-Key': key}
                try:
                    if beta and not hasattr(writer.beta, 'responses'):
                        sent = writer.post('/responses?beta=true', body=body,
                                           options={'headers': headers}, cast_to=object)
                    else:
                        api = writer.beta.responses if beta else writer.responses
                        sent = api.create(**body, extra_headers=headers)
                    if not sync:
                        await sent
                    raise AssertionError('expected lost creation response')
                except openai.APIConnectionError:
                    assert len(requests) == 1
                args = dict(key=key, beta=beta, capabilities=fixture['capabilities'])
                if sync:
                    result = stream_client.recover_stored_response(client, body, **args)
                else:
                    result = await stream_client.recover_stored_response_async(client, body, **args)
                assert result.id == case['response_id'] and result.status == 'completed'
                assert result.output[0].content[0].text.strip() == '42'
                assert client.max_retries == 2
                rows.append([key, result.id, requests])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return rows


async def main():
    fixture = json.load(sys.stdin)
    print(json.dumps(dict(version=openai.__version__, sync=await exercise(fixture, True),
                          async_=await exercise(fixture, False))))


asyncio.run(main())
