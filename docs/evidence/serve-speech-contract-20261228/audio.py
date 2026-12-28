"""Exercise all installed Python readers with the recorded PCM and explicit GET selector."""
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
import stream_client as reader

CASES = json.load(sys.stdin)


async def run(sync):
    results = {}

    def send(req):
        assert req.method == 'GET' and req.url.host == 'q4t.invalid'
        assert req.url.path == '/v1/responses/'+rid and len(sent) < 2
        sent.append(sorted(req.url.params.multi_items()))
        raw = row['lookup'] if len(sent) == 2 else row['wire']
        mime = 'text/event-stream' if req.url.params.get('stream') == 'true' else 'application/json'
        return httpx.Response(200, content=raw.encode(), headers={'content-type': mime})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://q4t.invalid/v1', api_key='fixture', http_client=transport, max_retries=0)
    try:
        for name, row in CASES.items():
            rid, sent = row['id'], []
            cursor = reader.ResponseStreamCursor(rid, row['after'])
            body = dict(extra_body=row['body'])
            query = dict(extra_query=dict(beta='true')) if row['beta'] else {}

            def lookup(identifier):
                return client.responses.retrieve(identifier, **query)

            opts = dict(request=body, cursor=cursor, retrieve_stored=lookup)
            try:
                if row['stream']:
                    window = {} if row['after'] is None else dict(starting_after=row['after'])
                    stream = client.responses.retrieve(rid, stream=True, **query, **window)
                    if sync:
                        with stream as events:
                            reply = reader.read_response_terminal(events, **opts)
                    else:
                        async with await stream as events:
                            reply = await reader.read_response_terminal_async(events, **opts)
                else:
                    item = lookup(rid)
                    reply = reader.read_response_resource(item if sync else await item, request=body)
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid, name
                outcome = 'rejected'
            else:
                assert reply.id == rid and reply.status == row['status']
                if row['digest']:
                    assert reply.q4t_audio['sha256'] == row['digest']
                outcome = reply.status
            results[name] = [sent, outcome, cursor.sequence_number, cursor.terminal]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
