"""Route real sync and async SDK reads into a private in-memory transport."""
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
import stream_client as reader

ROWS = json.load(sys.stdin)
AUTH = dict(key=bytes(range(32)), scope='团队/fixture/flow')


async def probe(sync):
    results = {}
    sent = []

    def handle(req):
        assert req.method == 'GET' and not req.content and req.url.host == 'q4t.invalid'
        assert req.url.path == '/v1/responses/' + rid
        assert len(sent) < 2
        first = not sent and mode in ('signed', 'live')
        stream = mode != 'get'
        query = dict(beta='true') if beta else {}
        if stream:
            query['stream'] = 'true'
            if not first:
                query['starting_after'] = str(row['position'])
        assert sorted(req.url.params.multi_items()) == sorted(query.items()), (name, req.url)
        sent.append(req.url.raw_path.decode())
        return httpx.Response(200, content=row['prefix' if first else 'raw'].encode(),
                              headers={'content-type': 'text/event-stream' if stream else 'application/json'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=2)

    async def read(operation, **kwargs):
        method = getattr(reader, operation if sync else operation + '_async')
        request = row.get('resume', row['request']) if sent else row['request']
        result = method(client, request, beta=beta, **kwargs)
        return result if sync else await result

    try:
        for name, row in ROWS.items():
            rid, mode = row['rid'], row['mode']
            for beta in (False, True):
                sent.clear()
                cursor = reader.ResponseStreamCursor(rid, row['position'] if mode == 'numeric' else None)
                if mode in ('signed', 'live'):
                    try:
                        await read('resume_stored_response', cursor=cursor)
                    except reader.ResponseStreamProtocolError as exc:
                        assert 'before a terminal' in str(exc)
                    else:
                        raise AssertionError('premature terminal')
                    assert cursor.sequence_number == 1 and not cursor.saw_output
                    token = cursor.checkpoint(**AUTH)
                    token = row.get('token', token)
                    if mode == 'signed':
                        cursor = reader.ResponseStreamCursor.from_checkpoint(token, response_id=rid, **AUTH)
                value = error = None
                try:
                    if mode == 'get':
                        result = await read('retrieve_stored_response', response_id=rid)
                    else:
                        result = await read('resume_stored_response', cursor=cursor)
                except reader.ResponseStreamProtocolError as exc:
                    error = str(exc)
                    assert mode in ('live', 'signed') and cursor.checkpoint(**AUTH) == token, (name, error)
                else:
                    assert result.id == rid and result.status == 'completed'
                    options = dict(request=row.get('resume', row['request']), response_id=rid)
                    calls = reader.response_client_calls(result, **options)
                    text = reader.response_structured_text(result, **options)
                    assert bool(calls) != bool(text)
                    value = [call.call_id for call in calls] if calls else text
                results[name + ('/beta' if beta else '/ordinary')] = dict(
                    sent=list(sent), terminal=cursor.terminal, sequence=cursor.sequence_number,
                    value=value, error=error)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(probe(True)),
                      asynchronous=asyncio.run(probe(False)))))
