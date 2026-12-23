"""Use real sync and async SDK adapters with no network or retries."""
import asyncio
from copy import deepcopy
import json
import secrets
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api, tool_input_recovery as tools


async def check(sync, original, beta):
    row, sent = deepcopy(original), []
    src, mode = row['source'], row['mode']
    parent, results, body = src['resource'], src['results'], row['body']
    opts = dict(request=src['request'], response_id=parent['id'], before=row['before'],
                parent_prompt_version=src['version'], tool_history=src['history'], submission_targets=row['proof'], beta=beta,
                limit=row['limit'], max_pages=row['budget'])
    if mode == 'resume':
        cursor = api.ResponseStreamCursor()
        key, scope = secrets.token_bytes(32), 'program'
        bindings = tools.tool_followup_bindings(parent, results, body, **opts)
        try:
            api.read_response_terminal(row['prefix'], request=body, cursor=cursor, **bindings)
        except api.ResponseStreamProtocolError as e:
            assert 'before a terminal' in str(e), e
        assert cursor.sequence_number == row['after'] and not cursor.terminal
        checkpoint = cursor.checkpoint(key=key, scope=scope)
        opts.update(checkpoint=checkpoint, checkpoint_key=key, checkpoint_scope=scope)
    if mode == 'key':
        opts.update(key=row['key'], capabilities=row['capabilities'])
    else:
        opts.update(followup_id=row['rid'])
    method = dict(get='read', key='recover', resume='resume')[mode] + '_tool_followup'
    call = getattr(tools, method if sync else method + '_async')

    def handle(req):
        assert req.url.host == 'q4t.invalid' and len(sent) < row['calls']
        if not sent and mode == 'key':
            assert req.method == 'POST' and req.headers['idempotency-key'] == row['key']
            assert json.loads(req.content) == dict(body, q4t_replay_only=True)
        else:
            assert req.method == 'GET' and not req.content and 'idempotency-key' not in req.headers
        payload = row['pages'][len(sent)-1] if sent else row['reply']
        sent.append([req.method, req.url.raw_path.decode()])
        if isinstance(payload, str):
            return httpx.Response(200, content=payload.encode(), headers={'content-type':'text/event-stream'})
        return httpx.Response(200, json=payload)

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2, http_client=transport)
    try:
        value = call(client, parent, results, body, **opts)
        reply = value if sync else await value
        assert reply.id == row['rid'] and reply.status == 'completed'
        outcome = reply.output[0].name
    except api.ResponseStreamProtocolError as error:
        outcome = str(error)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    assert row == original
    if mode == 'resume':
        assert cursor.checkpoint(key=key, scope=scope) == checkpoint
    return [outcome, sent]


async def run(sync):
    return {str(int(beta))+'/'+name:await check(sync, row, beta)
            for name, row in fixtures.items() for beta in (False,True)}


fixtures = json.load(sys.stdin)
print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
