"""AsyncOpenAI on TLS. Deliver only the first event or lose the JSON receipt."""
import asyncio
import json
import os
from pathlib import Path
import re
import ssl
import sys

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path.cwd()))
from tools.examples import response_project_receipt as app

cfg = json.load(sys.stdin)
operation = Path(cfg['path'])
action = cfg['action']
sent = 0
interrupted = False


def emit(**row):
    print(json.dumps(row), flush=True)


async def send(req):
    global sent
    assert sent < cfg['allowance'] and req.method == 'POST'
    assert str(req.url) == cfg['url'] + '/chat/completions'
    assert req.headers['x-stainless-retry-count'] == '0'
    assert 'OpenAI-Beta' not in req.headers
    sent += 1
    emit(key=req.headers['idempotency-key'], body=json.loads(req.content), retries=0)


class FirstEvent(httpx.AsyncByteStream):
    def __init__(self, original):
        self.original = original

    async def __aiter__(self):
        global interrupted
        # Let the server finish. Deliver a single complete frame to the SDK
        # consumer, then fail before it sees any subsequent bytes or EOF.
        raw = b''.join([part async for part in self.original])
        assert len(raw) < 65536 and b'[DONE]' in raw
        end = re.search(rb'\r?\n\r?\n', raw).end()
        yield raw[:end]
        assert (operation/'received').stat().st_size > 32
        interrupted = True
        raise ConnectionResetError('test stream cut')

    async def aclose(self):
        await self.original.aclose()


async def headers(reply):
    global interrupted
    assert reply.status_code == 200 and not reply.is_stream_consumed
    emit(http=reply.status_code, mime=reply.headers['content-type'])
    if action == 'cut':
        reply.stream = FirstEvent(reply.stream)
    if action == 'drop' and sent == 2:
        interrupted = True
        await reply.aclose()
        raise ConnectionResetError('test lost answer body')


async def main():
    assert openai.__version__ == cfg['version']
    opts = dict(trust_env=False, follow_redirects=True,
                verify=ssl.create_default_context(cafile=cfg['ca']),
                event_hooks={'request': [send], 'response': [headers]})
    async with openai.AsyncOpenAI(base_url=cfg['url'], api_key=cfg['token'],
                                  max_retries=2, timeout=32,
                                  http_client=httpx.AsyncClient(**opts)) as client:
        job = app.ChatReleaseLookup(operation, client, **cfg['settings'])
        method = job.start_async if action == 'cut' else job.resume_async
        try:
            proof = await method(capabilities=cfg['caps'])
        except (openai.APIConnectionError, ConnectionResetError):
            assert interrupted and sent == cfg['allowance']
            emit(interruption=action)
        else:
            assert action in ('resume', 'local')
            emit(proof=proof)


asyncio.run(main())
