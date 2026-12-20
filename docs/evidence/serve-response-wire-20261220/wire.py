"""Exercise the generated synchronous and asynchronous resources in memory."""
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

cases = json.load(sys.stdin)


async def run(sync):
    sent, replies = [], {}

    class Events(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            state.append('read')
            yield case['raw'].encode()

        async def __aiter__(self):
            for item in self:
                yield item

        def close(self):
            state.append('closed')

        async def aclose(self):
            self.close()

    def handle(req):
        assert req.url.host == 'q4t.invalid'
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'), req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        assert len(sent) == 1
        if streaming:
            return httpx.Response(case['status'], stream=Events(), headers=case['headers'])
        raw = case['raw'].encode().replace(b'@invalid@', bytes([255]))
        payload = dict(stream=Events()) if case.get('no_auto_length') else dict(content=raw)
        return httpx.Response(case['status'], **payload, headers={
            'content-type': 'application/json; charset=utf-8', 'x-request-id': 'test-id',
            'x-should-retry': 'true', **case['headers']})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=2)
    try:
        for case in cases['rows']:
            sent.clear()
            action = case['action']
            streaming = action in ('stream', 'resume')
            state, cursor = [], None
            names = dict(retrieve='retrieve_stored_response', recover='recover_stored_response',
                         stream='recover_stored_response', resume='resume_stored_response',
                         cancel='cancel_background_response', conversation='recover_stored_write')
            call = getattr(api, names[action] + ('' if sync else '_async'))
            opts = dict(key='original', capabilities=cases['capabilities'])
            try:
                if action == 'conversation':
                    reply = call(client, '/v1/conversations', case['request'], **opts)
                else:
                    if action == 'resume':
                        cursor = api.ResponseStreamCursor(case['id'], case['position'])
                        opts = dict(cursor=cursor)
                    elif action not in ('recover', 'stream'):
                        opts = dict(response_id=case['id'])
                    multi = case['beta'] and action in ('cancel', 'recover')
                    reply = call(client, case['request'], beta=case['beta'], multi_agent=multi, **opts)
                data = reply if sync else await reply
                if action == 'conversation':
                    assert isinstance(data, dict) and data['id'] == case['id']
                else:
                    assert data.id == case['id'] and data.status == 'completed'
                    assert data.output[0].content[0].text.strip() == '42'
                    assert callable(data.to_dict)
                outcome = 'ok'
            except api.ResponsePending as exc:
                assert exc.response_id == case['id'] and exc.status == 'queued'
                outcome = 'pending'
            except api.ResponseStreamProtocolError:
                outcome = 'protocol'
            except openai.APIStatusError as exc:
                assert exc.status_code == case['status']
                outcome = str(exc.status_code)
            except (ValueError, AttributeError, TypeError) as exc:
                if case['name'].split('/')[-1] not in ('type', 'encoding'):
                    raise
                outcome = type(exc).__name__
            assert len(sent) == 1 and client.max_retries == 2 and transport.follow_redirects
            if streaming:
                assert state == (['closed'] if outcome == 'protocol' else ['read', 'closed']), state
                if cursor:
                    assert cursor.terminal == (outcome == 'ok')
                    assert cursor.sequence_number == (9 if cursor.terminal else case['position'])
            replies[case['name']] = [sent[0], outcome]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return replies


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
