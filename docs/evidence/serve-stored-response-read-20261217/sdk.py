"""One real synchronous or asynchronous SDK retrieve with a private test transport."""
import asyncio
import json
import sys
from urllib.parse import parse_qsl, urlsplit
import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0,sys.argv[1])
from tools.serve_responses import stream_client as reader
tests = json.load(sys.stdin)
output = []


def run(row, asynchronous):
    attempts = []
    def get(req):
        url = urlsplit(str(req.url))
        assert req.method == 'GET' and not req.content and 'idempotency-key' not in req.headers
        assert url.path == '/v1/responses/'+row['id'] and url.netloc == 'q4t.invalid'
        assert req.headers.get('x-stainless-retry-count') == '0'
        assert ('responses_multi_agent=v1' in req.headers.get('openai-beta','')) == row['selector']
        selectors = []
        for name,value in parse_qsl(url.query, keep_blank_values=True):
            if (name,value)==('beta','true'):
                continue
            assert name in ('include','include[]'),(name,value)
            selectors.append(value)
        assert selectors == row['include']
        attempts.append(dict(method=req.method,path=url.path,query=url.query,
                             retry=req.headers['x-stainless-retry-count'],selector=row['selector']))
        assert len(attempts)==1
        return httpx.Response(row['status'],content=row['raw'].encode(),headers={'content-type':'application/json'})
    mock = httpx.MockTransport(get)
    args = dict(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=2)
    opts = dict(response_id=row['id'], multi_agent=row['selector'], retrieval_include=row['include'])
    async def retrieve():
        async with openai.AsyncOpenAI(**args,http_client=httpx.AsyncClient(transport=mock)) as client:
            return await reader.retrieve_stored_response_async(client,row['body'],**opts)
    try:
        if asynchronous:
            response = asyncio.run(retrieve())
        else:
            with openai.OpenAI(**args,http_client=httpx.Client(transport=mock)) as client:
                response = reader.retrieve_stored_response(client,row['body'],**opts)
    except reader.ResponsePending as pending:
        assert pending.response_id == row['id']
        outcome = pending.status
    except reader.ResponseStreamProtocolError:
        outcome = 'invalid'
    except openai.APIStatusError as error:
        outcome = error.status_code
    else:
        assert response.id == row['id'] and response.status == 'completed'
        obj = json.loads(row['raw'])
        assert [part.model_dump(mode='json',by_alias=True,exclude_unset=True) for part in response.output] == obj['output']
        outcome = response.status
    assert (outcome,len(attempts))==(row['outcome'],1),(row['name'],outcome)
    output.append(dict(name=row['name'],mode='async' if asynchronous else 'sync',attempts=attempts,outcome=outcome))


for asynchronous in (False,True):
    for test in tests:
        run(test,asynchronous)
print(json.dumps(dict(sdk='python-'+openai.__version__,cases=output)))
