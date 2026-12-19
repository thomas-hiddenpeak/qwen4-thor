"""Read the SDK stream and optional same-ID diagnostic from an in-memory transport."""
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

CASES = json.load(sys.stdin)


async def run(sync):
    results = {}

    def get(req):
        assert req.method == 'GET' and req.url.host == 'q4t.invalid'
        assert req.url.path == '/v1/responses/' + rid
        stream = not reads and mode != "get"
        query = dict(stream='true') if stream else {}
        if beta:
            query['beta'] = 'true'
        if stream and after is not None:
            query.update(starting_after=str(after))
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        assert len(reads) == (1 if not stream and mode == 'lookup' else 0)
        reads.append(stream)
        return httpx.Response(200, content=row['wire' if stream else 'saved'].encode(),
                              headers={'content-type': 'text/event-stream' if stream else 'application/json'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(get), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://q4t.invalid/v1', api_key='fixture', http_client=transport, max_retries=0)
    try:
        for name, row in CASES.items():
            rid, after = row['rid'], row['after']
            cursor = reader.ResponseStreamCursor(rid, after)
            body, mode, beta = row['body'], row['mode'], row['beta']
            options = dict(cursor=cursor, request=body, retrieve_stored=client.responses.retrieve)
            reads = []
            try:
                if mode == 'lookup':
                    stream = client.responses.retrieve(rid, stream=True)
                    if sync:
                        with stream:
                            value = reader.read_response_terminal(stream, **options)
                    else:
                        async with await stream as events:
                            value = await reader.read_response_terminal_async(events, **options)
                elif mode == 'get':
                    value = (reader.retrieve_stored_response(client, body, response_id=rid, beta=beta) if sync else
                             await reader.retrieve_stored_response_async(client, body, response_id=rid, beta=beta))
                else:
                    value = (reader.resume_stored_response(client, body, cursor=cursor, beta=beta) if sync else
                             await reader.resume_stored_response_async(client, body, cursor=cursor, beta=beta))
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid
                state = 'rejected'
            else:
                assert value.id == rid
                state = value.status
                calls = reader.response_client_calls(value, request=body)
                text = reader.response_structured_text(value, request=body)
                if text is not None:
                    assert text == ('{"revision": 791}' if calls else '{"revision": 792}'), name
                    state = 'answer'
                if calls:
                    assert [x.call_id for x in calls] == ['call_878']
                    state = 'tool-and-commentary' if text is not None else 'tool'
            results[name] = [reads, state, cursor.terminal, cursor.sequence_number]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
