"""Forward only request body and SDK retry ordinal to the isolated TLS test driver."""
import json
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

body=json.loads(input())
attempts=[]
def send(request):
    assert request.method=='POST' and str(request.url) in ('https://q4t.invalid/v1/responses','https://q4t.invalid/v1/responses?beta=true')
    count=request.headers.get('x-stainless-retry-count')
    assert json.loads(request.content)==body
    attempts.append(count)
    print(json.dumps(dict(retry=count,body=request.content.decode(),path=str(request.url).removeprefix('https://q4t.invalid'))),flush=True)
    reply=json.loads(input())
    if reply.get('lost'):
        raise httpx.ReadError('test transport suppressed first response',request=request)
    return httpx.Response(reply['status'],content=reply['body'].encode(),headers=reply['headers'])

with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=2,
                   http_client=httpx.Client(transport=httpx.MockTransport(send))) as client:
    try:
        client.responses.create(**body)
    except openai.APIStatusError as exc:
        assert exc.status_code==409 and exc.code=='response_creation_outcome_unknown'
        assert attempts==['0','1']
        print(json.dumps(dict(sdk='python-'+openai.__version__,attempts=attempts,status=exc.status_code,code=exc.code)),flush=True)
    else:
        raise AssertionError('retry unexpectedly succeeded')
