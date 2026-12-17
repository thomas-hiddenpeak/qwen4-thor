"""Submit only local, single-attempt Chat receipt lookups with both Python SDK clients."""
import asyncio
from hashlib import sha256
import json
import sys

import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx


def project(reply, stream):
    if stream:
        assert reply and len({e.id for e in reply}) == 1 and not reply[-1].choices
        parts = [choice for event in reply for choice in event.choices]
        assert all(part.index == 0 for part in parts)
        assert parts[-1].finish_reason and not any(part.finish_reason for part in parts[:-1])
        text = ''.join(part.delta.content or '' for part in parts)
        calls = [tool for part in parts for tool in part.delta.tool_calls or []]
        assert all(tool.index == 0 for tool in calls)
        tool = None
        if calls:
            ids = [c.id for c in calls if c.id is not None]
            assert len(ids) == 1 and [c.type for c in calls if c.type] == ['function']
            tool = [ids[0], ''.join(c.function.name or '' for c in calls),
                    ''.join(c.function.arguments or '' for c in calls)]
        reply, finish = reply[-1], parts[-1].finish_reason
    else:
        choice, = reply.choices
        assert not choice.message.tool_calls and choice.index == 0
        text, tool, finish = choice.message.content, None, choice.finish_reason
    usage = reply.usage
    return dict(id=reply.id, finish=finish, text=text, tool=tool,
                usage=[usage.prompt_tokens, usage.completion_tokens, usage.total_tokens])


async def read(case, asynchronous):
    calls = []

    def serve(request):
        assert request.method == 'POST' and str(request.url) == 'https://q4t.invalid/v1/chat/completions'
        body = json.loads(request.content)
        assert body['q4t_replay_only'] is True and body['store'] is True
        key = request.headers.get_list('idempotency-key')
        assert key == [case['key']]
        calls.append(dict(body=body, key=key[0], retry=request.headers.get('x-stainless-retry-count')))
        return httpx.Response(case['status'], content=case['wire'].encode(), headers=case['headers'])

    body = case['body']
    fields = {'model', 'messages', 'stream', 'stream_options', 'max_tokens', 'seed',
              'temperature', 'store', 'tools', 'tool_choice', 'parallel_tool_calls'}
    args = dict(extra_headers={'Idempotency-Key': case['key']},
                extra_body={k: v for k, v in body.items() if k not in fields},
                **{k: v for k, v in body.items() if k in fields})
    opts = dict(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0)
    transport = httpx.MockTransport(serve)
    try:
        if asynchronous:
            http = httpx.AsyncClient(transport=transport)
            async with openai.AsyncOpenAI(http_client=http, **opts) as sdk:
                reply = await sdk.chat.completions.create(**args)
                value = [item async for item in reply] if body['stream'] else reply
        else:
            http = httpx.Client(transport=transport)
            with openai.OpenAI(http_client=http, **opts) as sdk:
                reply = sdk.chat.completions.create(**args)
                value = list(reply) if body['stream'] else reply
        result = project(value, body['stream'])
    except openai.ConflictError as error:
        result = dict(status=error.status_code, code=error.code)
    return dict(calls=calls, result=result, wire=sha256(case['wire'].encode()).hexdigest())


async def main():
    cases = json.load(sys.stdin)
    results = {}
    for mode in ('lookup_sync', 'lookup_async'):
        results[mode] = {name: await read(item, mode == 'lookup_async') for name, item in cases.items()}
    print(json.dumps(dict(sdk='python-' + openai.__version__, results=results)))


if __name__ == '__main__':
    asyncio.run(main())
