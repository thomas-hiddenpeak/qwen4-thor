"""Inspect actual SDK retries using a closed, in-memory transport."""
import asyncio
import json
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx


async def one(sync, mode):
    trace = []

    def send(request):
        assert request.method == 'DELETE'
        assert str(request.url) == 'https://q4t.invalid/v1/chat/completions/chatcmpl_test'
        trace.append(request.headers.get('x-stainless-retry-count'))
        if len(trace) == 1 and mode == 'lost':
            raise httpx.ReadError('reply dropped', request=request)
        return httpx.Response(409, headers={'x-should-retry': 'false'},
                              json={'error': {'code': 'stored_write_outcome_unknown',
                                              'message': 'Outcome unknown'}})

    async def receive(request):
        return send(request)

    cls = openai.OpenAI if sync else openai.AsyncOpenAI
    transport = httpx.MockTransport(send if sync else receive)
    http = (httpx.Client if sync else httpx.AsyncClient)(transport=transport)
    client = cls(http_client=http, api_key='fixture', max_retries=2,
                 base_url='https://q4t.invalid/v1')
    try:
        reply = client.chat.completions.delete('chatcmpl_test')
        if not sync:
            await reply
        raise AssertionError('accepted error')
    except openai.APIStatusError as exc:
        assert exc.status_code == 409
        return trace
    finally:
        if sync:
            client.close()
        else:
            await client.close()


async def main():
    print(json.dumps({'version': openai.__version__,
                      'reports': {mode: {how: await one(mode == 'sync', how)
                                        for how in ('lost', 'conflict')}
                                  for mode in ('sync', 'async')}}))


asyncio.run(main())
