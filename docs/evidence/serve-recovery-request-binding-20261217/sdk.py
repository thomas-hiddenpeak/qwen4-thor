"""One SDK lookup per case, through a private mock transport."""
import asyncio
import json
import sys
import os
import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as reader

test = json.load(sys.stdin)
output = []
def run_case(row, asynchronous):
    requests = []
    def send(request):
        assert request.method == 'POST' and request.url.path == '/v1/responses'
        assert request.headers['idempotency-key'] == row['key']
        assert ('responses_multi_agent=v1' in request.headers.get('openai-beta', '')) == bool(row.get('selector'))
        assert json.loads(request.content) == dict(row['request'], q4t_replay_only=True), request.content[:255]
        requests.append([request.method, request.headers.get('x-stainless-retry-count'), request.url.path])
        assert len(requests) == 1
        mime = 'text/event-stream' if row['request'].get('stream') else 'application/json'
        return httpx.Response(row['status'], content=row['raw'].encode(), headers={'content-type':mime})
    args = dict(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2)
    opts = dict(capabilities=test['capabilities'], key=row['key'],
                multi_agent=row.get('selector',False), response_id=row.get('expected'))
    mock = httpx.MockTransport(send)
    async def call():
        async with openai.AsyncOpenAI(**args, http_client=httpx.AsyncClient(transport=mock)) as client:
            return await reader.recover_stored_response_async(client, row['request'], **opts)
    try:
        if asynchronous:
            result = asyncio.run(call())
        else:
            with openai.OpenAI(**args, http_client=httpx.Client(transport=mock)) as client:
                result = reader.recover_stored_response(client, row['request'], **opts)
    except reader.ResponsePending as pending:
        assert pending.response_id == test['ids']['background']
        outcome = pending.status
    except reader.ResponseStreamProtocolError:
        outcome = 'invalid'
    except openai.APIStatusError as error:
        outcome = error.status_code
    else:
        assert result.id == row.get('accepted_id', test['ids']['sse' if row['request'].get('stream') else 'background'])
        assert result.output_text.strip() == '42'
        outcome = result.status
    assert outcome == row['outcome'] and len(requests) == 1, (row['name'], outcome)
    output.append(dict(name=row['name'], asynchronous=asynchronous, requests=requests, outcome=outcome))

for asynchronous in (False, True):
    for row in test['rows']:
        run_case(row, asynchronous)
print(json.dumps(dict(sdk='python-'+openai.__version__, cases=output)))
