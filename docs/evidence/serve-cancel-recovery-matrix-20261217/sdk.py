"""Exercise the actual sync and async cancellation methods and our single-read recovery."""
import asyncio,sys,json
from urllib.parse import urlsplit
import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx
sys.path.insert(0,sys.argv[1])
from tools.serve_responses import stream_client as reader
results=[]
tests=json.load(sys.stdin)

def run(case,asynchronous):
    seen=[]
    rid=case['id']
    def handle(req):
        url=urlsplit(str(req.url))
        method=req.method
        assert url.netloc=='q4t.invalid' and url.query in ('','beta=true')
        assert method in ('POST','GET') and url.path=='/v1/responses/'+rid+('/cancel' if method=='POST' else '')
        assert not req.content and 'idempotency-key' not in req.headers
        seen.append([method,req.headers.get('x-stainless-retry-count')])
        headers={'content-type':'application/json'}
        if method=='POST' and case['header'] is not None:headers['x-should-retry']=case['header']
        k='reply' if method=='GET' else 'raw'
        return httpx.Response(200 if method=='GET' else 503,content=case[k].encode(),headers=headers)
    mock=httpx.MockTransport(handle)
    opts=dict(api_key='offline',base_url='https://q4t.invalid/v1',max_retries=case['limit'])
    def check(exc):
        assert exc.status_code==503 and exc.code=='response_read_memory_exhausted'
    async def asynchronous_run():
        async with openai.AsyncOpenAI(**opts,http_client=httpx.AsyncClient(transport=mock)) as client:
            try:await client.responses.cancel(rid)
            except openai.APIStatusError as exc:check(exc)
            else:raise AssertionError('no error')
            return await reader.retrieve_stored_response_async(client,case['body'],response_id=rid)
    if asynchronous:
        response=asyncio.run(asynchronous_run())
    else:
        with openai.OpenAI(**opts,http_client=httpx.Client(transport=mock)) as client:
            try:client.responses.cancel(rid)
            except openai.APIStatusError as exc:check(exc)
            else:raise AssertionError('no error')
            response=reader.retrieve_stored_response(client,case['body'],response_id=rid)
    assert response.id==rid and response.status==case['outcome']
    results.append(dict(name=case['name'],mode='async' if asynchronous else 'sync',sent=seen,outcome=response.status))
for mode in (False,True):
    for case in tests:run(case,mode)
print(json.dumps(dict(sdk='python-'+openai.__version__,cases=results)))
