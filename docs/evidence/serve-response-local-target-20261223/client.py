"""Audit the SDK boundary. Never contact a real endpoint."""
import asyncio
from copy import deepcopy
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api


async def check(sync, original, beta):
    row, sent = deepcopy(original), []
    mode, rid, body = row['method'], row['rid'], row['body']
    lookup = mode.startswith(('key','unknown'))
    opts = dict(beta=beta, tool_history=row['history'], prompt_version=row['template'])
    if rid:
        opts['response_id'] = rid
    cursor = None
    if lookup:
        opts.update(key='original-program', capabilities=row['capabilities'])
        name = 'recover_stored_response'
    elif mode == 'cancel':
        name = 'cancel_background_response'
    elif mode == 'resume':
        cursor = api.ResponseStreamCursor(opts.pop('response_id'), 1)
        opts['cursor'] = cursor
        name = 'resume_stored_response'
    else:
        name = 'retrieve_stored_response'
    call = getattr(api, name if sync else name + '_async')

    def handle(req):
        assert req.url.host == 'q4t.invalid' and not sent
        if lookup:
            assert req.method == 'POST' and req.headers['idempotency-key'] == 'original-program'
            assert json.loads(req.content) == dict(body, q4t_replay_only=True)
        elif mode == 'cancel':
            assert req.method == 'POST' and req.content in (b'',b'{}')
        else:
            assert req.method == 'GET' and not req.content
        sent.append([req.method, req.url.raw_path.decode()])
        if isinstance(row['reply'], str):
            return httpx.Response(200, content=row['reply'].encode(), headers={'content-type':'text/event-stream'})
        return httpx.Response(200, json=row['reply'])

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2, http_client=transport)
    try:
        result = call(client, body, **opts)
        reply = result if sync else await result
        assert reply.status == 'completed' and reply.output[0].name == 'read_release'
        outcome = ['ok',reply.id]
    except api.ResponseStreamProtocolError as error:
        outcome = [str(error),error.response_id]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    assert row == original
    return [outcome, sent, [cursor.sequence_number,cursor.terminal] if cursor else None]


async def run(sync):
    return {str(int(beta))+'/'+name:await check(sync, row, beta)
            for name, row in fixtures.items() for beta in (False,True)}


fixtures = json.load(sys.stdin)
print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
