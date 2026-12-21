"""Exercise the page reader from source and the SSE reader from the chosen archive."""
import asyncio
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path[:0] = [str(Path(sys.argv[1])/'tools/serve_responses'), str(Path(sys.argv[2])/'tools/serve_responses')]
import stream_client as api
import write_client as pages

rows = json.load(sys.stdin)
auth = dict(key=bytes(range(32)), scope='fixture/project')


async def run(sync):
    def handle(req):
        assert req.method == 'GET' and req.url.host == 'q4t.invalid' and not req.content
        assert req.headers['x-stainless-retry-count'] == '0'
        path, query, data = row['plan'][len(calls)]
        assert req.url.path == path
        observed = [(k.removesuffix('[]'), v) for k, v in req.url.params.multi_items()]
        assert sorted(observed) == sorted(query.items()), observed
        calls.append(path)
        if row['edit'] in ('raw-stream', 'raw-get') and path.endswith(row['rid']):
            raw = data if isinstance(data, str) else json.dumps(data)
            changed = raw.replace('"retry": 0.5', '"retry": 0.50000000000000001')
            assert changed != raw
            mime = 'text/event-stream' if isinstance(data, str) else 'application/json'
            return httpx.Response(200, headers={'content-type': mime}, content=changed.encode())
        if row['edit'] == 'raw-page' and len(calls) == len(row['items']):
            raw = json.dumps(data).replace('"retry": 0.5', '"retry": 0.50000000000000001')
            return httpx.Response(200, headers={'content-type': 'application/json'}, content=raw.encode())
        if isinstance(data, str):
            return httpx.Response(200, headers={'content-type': 'text/event-stream'}, content=data.encode())
        return httpx.Response(200, json=data)

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=http, max_retries=0)

    async def read(module, method, *args, **kw):
        result = getattr(module, method if sync else method + '_async')(*args, **kw)
        return result if sync else await result

    async def events(raw):
        for event in raw:
            yield event

    results = {}
    try:
        for key, row in rows.items():
            calls, seen, records = [], [], []
            route, body, rid = row['route'], row['request'], row['rid']
            for item in row['items']:
                opts = dict(include=['message.output_text.logprobs'])
                if route == 'item':
                    entry = await read(pages, 'read_conversation_item', client, 'conv_q', item['id'], **opts)
                else:
                    opts.update(processed_ids=seen, order='asc', limit=1)
                    if route == 'input':
                        page = await read(pages, 'read_response_input_page', client,
                                          row['origin']['previous_response_id'], beta=row['beta'], **opts)
                    else:
                        page = await read(pages, 'read_conversation_item_page', client, 'conv_q', **opts)
                    entry, = page['data']
                if row['edit'] == 'raw-page' and item['type'] == 'mcp_call':
                    item['error']['content']['retry'] = Decimal('0.50000000000000001')
                assert entry == item and len(seen) == len(records)
                seen.append(entry['id'])
                records.append(entry)
            assert len(calls) == len(seen)
            history = dict(inherited=dict(row['origin'], items=records))
            cursor = api.ResponseStreamCursor(rid)
            token = None
            try:
                if body['stream']:
                    prefix = row['prefix'] if sync else events(row['prefix'])
                    try:
                        await read(api, 'read_response_terminal', prefix, cursor=cursor, request=body,
                                   tool_history=history)
                    except api.ResponseStreamProtocolError as problem:
                        if 'before a terminal' not in str(problem):
                            raise
                    else:
                        raise AssertionError('accepted incomplete stream')
                    assert cursor.sequence_number == 0, (key, cursor.sequence_number)
                    token = cursor.checkpoint(**auth)
                    cursor = api.ResponseStreamCursor.from_checkpoint(token, response_id=rid, **auth)
                    if row['edit'] == 'owner':
                        history['inherited'][next(iter(row['origin']))] = 'different'
                    if row['edit'] == 'number':
                        records[0]['content'][0]['logprobs'][0]['logprob'] = -0.75
                    value = await read(api, 'resume_stored_response', client, body, cursor=cursor,
                                       tool_history=history, beta=row['beta'])
                else:
                    value = await read(api, 'retrieve_stored_response', client, body, response_id=rid,
                                       tool_history=history, beta=row['beta'])
            except api.ResponseStreamProtocolError as problem:
                assert problem.response_id == rid, (key, str(problem))
                state = str(problem)
                if token:
                    assert cursor.checkpoint(**auth) == token
            else:
                assert value.id == rid and api.response_client_calls(value, request=body, tool_history=history) == []
                state = value.status
            results[key] = [state, cursor.sequence_number, cursor.terminal, len(calls)-len(seen),
                            hashlib.sha256(token.encode()).hexdigest() if token else None]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), asynchronous=asyncio.run(run(False)))))
