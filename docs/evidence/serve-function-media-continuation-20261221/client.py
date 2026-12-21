"""Exercise each installed OpenAI Python SDK through in-memory transports."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
from stream_client import ResponseStreamProtocolError, response_tool_outputs, verified_response_tool_submission

rows = json.load(sys.stdin)


async def exercise(sync):
    records = {}
    sent = []

    def respond(request):
        assert request.url.host == 'q4t.invalid'
        sent.append([request.method, request.url.raw_path.decode(), json.loads(request.content)])
        return httpx.Response(200, json={})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(respond), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, base_url='https://q4t.invalid/v1', api_key='fixture', max_retries=0)
    try:
        for name, row in rows.items():
            original = deepcopy(row)
            reply, results, body = row['resource'], row['results'], row['body']
            opts = dict(request=row['request'], response_id=reply['id'], tool_history=row['history'])
            append = row['route'] == 'append'
            direct = dict(conversation_id='conv_test') if append else {}
            built = checked = False
            try:
                values = response_tool_outputs(reply, results, **opts, **(direct if sys.argv[2]=='new' else {}))
                assert values == body['items' if append else 'input']
                built = True
            except ResponseStreamProtocolError:
                pass
            try:
                request = verified_response_tool_submission(reply, results, body, **opts, **direct)
                assert request == body
                checked = True
            except ResponseStreamProtocolError:
                pass
            assert original == row
            for beta in ((False,) if append else (False,True)):
                sent.clear()
                if built and checked:
                    if append:
                        task = client.conversations.items.create('conv_test', **request)
                    else:
                        task = client.responses.create(**request, extra_query={'beta':'true'} if beta else {})
                    if not sync:
                        await task
                records[('beta/' if beta else 'standard/')+name] = [built, checked, sent.copy()]
                assert original == row
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return records


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(exercise(True)),
                      asynchronous=asyncio.run(exercise(False)))))
