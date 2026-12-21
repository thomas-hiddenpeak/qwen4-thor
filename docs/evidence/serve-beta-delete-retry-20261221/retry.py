"""Observe one fixed Python SDK attempt pair. TLS is local to the test."""
import asyncio
from contextlib import AsyncExitStack
import json
import ssl
import sys

import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx


async def exercise(cfg):
    assert cfg['sdk'] == 'python-' + openai.__version__
    sync = cfg['mode'] == 'sync'
    url = cfg['origin']
    response_id = cfg['id']
    path = '/v1/responses/' + response_id + '?beta=true'
    beta = cfg['beta']
    calls = []

    def prepare(request):
        count = len(calls)
        headers = request.headers
        assert count < 2 and str(request.url) == url + path
        assert request.method == 'DELETE' and request.content == b''
        assert headers.get_list('authorization') == ['Bearer ' + cfg['key']]
        assert headers.get_list('x-stainless-retry-count') == [str(count)]
        assert headers.get_list('openai-beta') == ([beta] if beta else [])
        assert 'idempotency-key' not in headers
        row = dict(method=request.method, path=request.url.raw_path.decode('ascii'),
                   count=headers['x-stainless-retry-count'], beta=headers.get('openai-beta'))
        calls.append(row)
        if not count and cfg['loss'] == 'before':
            raise httpx.ReadError('simulated loss before delivery', request=request)
        return row

    def inspect(row, response):
        row.update(status=response.status_code, retry=response.headers.get_list('x-should-retry'),
                   body=response.json())
        if row['count'] == '0':
            raise httpx.ReadError('simulated lost response', request=response.request)
        return response

    def send(request):
        row = prepare(request)
        return inspect(row, wire.send(request))

    async def send_async(request):
        row = prepare(request)
        return inspect(row, await wire.send(request))

    context = ssl.create_default_context(cafile=cfg['ca'])
    async with AsyncExitStack() as stack:
        options = dict(verify=context, trust_env=False, timeout=12)
        if sync:
            wire = stack.enter_context(httpx.Client(**options))
        else:
            wire = await stack.enter_async_context(httpx.AsyncClient(**options))
        peer = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(send if sync else send_async), trust_env=False)
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            base_url=url + '/v1', api_key=cfg['key'], max_retries=2, http_client=peer)
        named = hasattr(client.beta, 'responses')
        try:
            if named:
                options = {'extra_headers': {'OpenAI-Beta': beta}} if beta else {}
                result = client.beta.responses.delete(response_id, **options)
            else:
                result = client.delete(path[3:], cast_to=object)
            if not sync:
                await result
            raise AssertionError('Unexpected successful deletion')
        except openai.APIStatusError as exc:
            return dict(sdk=cfg['sdk'], mode=cfg['mode'], loss=cfg['loss'],
                        access='resource' if named else 'sdk_delete',
                        calls=calls, status=exc.status_code, code=exc.code)
        finally:
            if sync:
                client.close()
            else:
                await client.close()


if __name__ == '__main__':
    print(json.dumps(asyncio.run(exercise(json.load(sys.stdin)))))
