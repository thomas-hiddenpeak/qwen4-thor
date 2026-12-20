"""Feed a real SDK Stream or AsyncStream from a memory-only byte source."""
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
import stream_client as api

fixture = json.load(sys.stdin)


async def run(sync):
    sent, results = [], {}

    class Bytes(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            raw = case['raw'].encode().replace(b'@invalid@', b'\xff')
            step = case['split'] or len(raw)
            for i in range(0, len(raw), step):
                yield raw[i:i+step]
            if case['result'] == 'disconnect':
                state.append('lost')
                raise httpx.ReadError('lost', request=self.request)
            state.append('eof')

        async def __aiter__(self):
            for chunk in self:
                yield chunk

        def close(self):
            state.append('closed')

        async def aclose(self):
            self.close()

    def handle(req):
        assert req.url.host == 'q4t.invalid'
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'), req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        stream = Bytes()
        stream.request = req
        return httpx.Response(200, stream=stream, headers={'content-type':'text/event-stream'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=2)
    try:
        for case in fixture['rows']:
            sent.clear()
            state, cursor = [], None
            if case['action'] == 'resume':
                name = 'resume_stored_response'
                cursor = api.ResponseStreamCursor(case['id'], case['position'])
                opts = dict(cursor=cursor)
            else:
                name = 'recover_stored_response'
                opts = dict(key='original', capabilities=fixture['capabilities'])
            call = getattr(api, name + ('' if sync else '_async'))
            try:
                task = call(client, case['request'], beta=case['beta'], **opts)
                data = task if sync else await task
                assert data.id == case['id'] and data.status == 'completed'
                assert data.output[0].content[0].text.strip() == '42' and callable(data.to_dict)
                outcome = 'ok'
            except api.ResponseStreamProtocolError:
                outcome = 'protocol'
            except (openai.APIConnectionError, httpx.ReadError) as exc:
                outcome = type(exc).__name__
            except (ValueError, openai.APIError) as exc:
                outcome = type(exc).__name__
            assert len(sent) == 1 and client.max_retries == 2 and transport.follow_redirects
            results[case['name']] = [sent[0], outcome, cursor.sequence_number if cursor else None,
                                     cursor.terminal if cursor else None, state]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await run(True), async_=await run(False))))


asyncio.run(main())
