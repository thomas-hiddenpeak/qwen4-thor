"""Send SDK reads through an in-memory transport and check the result and cursor."""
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
rows = json.load(sys.stdin)


async def run(sync):
    def handle(req):
        assert req.method == 'GET' and req.url.host == 'q4t.invalid'
        assert req.url.path == '/v1/responses/' + rid
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        calls.append(req.method)
        if mode == 'get':
            return httpx.Response(200, json=row['reply'])
        return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=row['wire'].encode())

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=http, max_retries=0)
    result = {}
    try:
        for name, row in rows.items():
            calls = []
            mode, rid, body = row['mode'], row['rid'], row['request']
            cursor = api.ResponseStreamCursor(rid, 5 if mode == 'suffix' else None)
            query = {'beta': 'true'} if row['beta'] else {}
            opts = dict(tool_history=row['history'], beta=row['beta'])
            if mode == 'get':
                opts.update(response_id=rid)
                read = api.retrieve_stored_response if sync else api.retrieve_stored_response_async
            else:
                opts.update(cursor=cursor)
                query.update(stream='true')
                if mode == 'suffix':
                    query.update(starting_after='5')
                read = api.resume_stored_response if sync else api.resume_stored_response_async
            try:
                value = read(client, body, **opts)
                if not sync:
                    value = await value
            except api.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid
                state = 'rejected'
            else:
                assert value.id == rid and api.response_client_calls(
                    value, request=body, tool_history=row['history']) == []
                state = value.status
            assert calls == ['GET']
            result[name] = [state, cursor.terminal, cursor.sequence_number]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), asynchronous=asyncio.run(run(False)))))
