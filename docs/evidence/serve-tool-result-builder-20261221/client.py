"""Exercise the installed Python SDKs over in-memory transports."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/serve_responses'))
import stream_client as api

cases = json.load(sys.stdin)


async def exercise(sync):
    sent = []
    def handler(req):
        assert req.url.host == 'q4t.invalid'
        sent.append([req.method, req.url.raw_path.decode(), json.loads(req.content) if req.content else None])
        return httpx.Response(200, json=row['resource'] if req.method == 'GET' else {})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handler), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=0)
    lookup = api.retrieve_stored_response if sync else api.retrieve_stored_response_async
    output = {}
    try:
        for beta in (False, True):
            for key, row in cases.items():
                if row.get('conversation') and beta:
                    continue
                resource, req = row['resource'], row['request']
                name = ('beta-' if beta else 'standard-') + key
                sent.clear()
                stage = 'read'
                try:
                    if row['get']:
                        reply = lookup(client, req, response_id=resource['id'], beta=beta)
                        resource = reply if sync else await reply
                    if not hasattr(api, 'response_tool_outputs'):
                        calls = api.response_client_calls(resource, request=req)
                        def field(item):
                            return item['call_id'] if isinstance(item, dict) else item.call_id
                        output[name] = ['calls', [field(item) for item in calls], sent.copy()]
                        continue
                    stage = 'build'
                    items = api.response_tool_outputs(resource, row['results'], request=req, tool_history=row.get('history'),
                        response_id=row.get('expected_id', row['resource']['id']), confirmed_call_ids=row['confirmed'])
                except api.ResponseStreamProtocolError:
                    output[name] = [stage, None, sent.copy()]
                    continue
                assert items == row['expected'], name
                if row.get('conversation'):
                    task = client.conversations.items.create(row['conversation'], items=items)
                else:
                    task = client.responses.create(model='qwen3.8-flash-next', input=items,
                        previous_response_id=row['resource']['id'], extra_query={'beta':'true'} if beta else {})
                if not sync:
                    await task
                output[name] = ['built', items, sent.copy()]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return output


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(exercise(True)),
                      asynchronous=asyncio.run(exercise(False)))))
