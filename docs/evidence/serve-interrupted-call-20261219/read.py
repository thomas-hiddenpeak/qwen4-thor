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
        stream = not reads
        query = dict(stream='true') if stream else {}
        if stream and after is not None:
            query.update(starting_after=str(after))
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        assert stream or (row['saved'] and len(reads) == 1)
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
            options = dict(cursor=cursor, request=row['body'], retrieve_stored=client.responses.retrieve)
            reads, calls = [], []
            query = {} if after is None else dict(starting_after=after)
            stream = client.responses.retrieve(rid, stream=True, **query)
            try:
                if sync:
                    with stream:
                        value = reader.read_response_terminal(stream, **options)
                else:
                    async with await stream as events:
                        value = await reader.read_response_terminal_async(events, **options)
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid
                state = 'rejected'
            else:
                assert value.id == rid
                state = value.status
                calls = reader.response_client_calls(value, request=row['body'])
            results[name] = dict(reads=reads, calls=calls, state=state, terminal=cursor.terminal,
                                 sequence=cursor.sequence_number)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
