"""Two SDK GETs on an in-process transport. No model, creation, or cancellation."""
import asyncio
import json
import sys
from urllib.parse import parse_qs, urlsplit

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as reader


def run(row, asynchronous):
    sent = []

    def handle(req):
        url = urlsplit(str(req.url))
        query = parse_qs(url.query)
        assert url.netloc == 'q4t.invalid' and req.method == 'GET' and not req.content
        assert url.path == '/v1/responses/' + row['id']
        assert set(query) <= {'stream', 'beta'} and len(sent) < 2
        replay = not sent
        assert query.get('stream') == (['true'] if replay else None)
        sent.append([req.method, url.path, replay, req.headers.get('x-stainless-retry-count')])
        headers = {'content-type': 'text/event-stream' if replay else 'application/json'}
        return httpx.Response(200 if replay else row['status'], headers=headers,
                              content=row['replay' if replay else 'raw'].encode())

    transport = httpx.MockTransport(handle)
    options = dict(api_key='offline', base_url='https://q4t.invalid/v1', max_retries=0)

    async def lookup():
        async with openai.AsyncOpenAI(**options, http_client=httpx.AsyncClient(transport=transport)) as c:
            events = await c.responses.retrieve(row['id'], stream=True)
            return await reader.read_response_terminal_async(
                events, request=row['body'], retrieve_stored=c.responses.retrieve)
    try:
        if asynchronous:
            resource = asyncio.run(lookup())
        else:
            with openai.OpenAI(**options, http_client=httpx.Client(transport=transport)) as c:
                events = c.responses.retrieve(row['id'], stream=True)
                resource = reader.read_response_terminal(
                    events, request=row['body'], retrieve_stored=c.responses.retrieve)
    except reader.ResponseStreamProtocolError:
        outcome = 'invalid'
    except openai.APIStatusError as error:
        assert error.code == json.loads(row['raw'])['error']['code']
        outcome = error.status_code
    else:
        assert resource.id == row['id']
        outcome = resource.status
        if row['expected'] == 'cancelled':
            assert resource.output[0].content[0].text == json.loads(row['raw'])['output'][0]['content'][0]['text']
    assert len(sent) == 2, (row['name'], sent, outcome)
    return dict(name=row['name'], mode='async' if asynchronous else 'sync', sent=sent, outcome=outcome)


rows = json.load(sys.stdin)
print(json.dumps(dict(sdk='python-' + openai.__version__,
                      cases=[run(row, mode) for mode in (False, True) for row in rows])))
