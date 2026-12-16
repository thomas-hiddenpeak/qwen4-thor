"""Forward only request body, test key and SDK retry ordinal to the isolated TLS test driver."""
import json
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

wire=json.loads(input())
body=wire['request']
attempts=[]
def send(request):
    assert request.method=='POST' and str(request.url) in ('https://q4t.invalid/v1/responses','https://q4t.invalid/v1/responses?beta=true')
    count=request.headers.get('x-stainless-retry-count')
    assert json.loads(request.content)==body
    attempts.append(count)
    print(json.dumps(dict(key=request.headers['idempotency-key'],retry=count,body=request.content.decode(),path=str(request.url).removeprefix('https://q4t.invalid'))),flush=True)
    reply=json.loads(input())
    if reply.get('lost'):
        raise httpx.ReadError('test transport suppressed first response',request=request)
    return httpx.Response(reply['status'],content=reply['body'].encode(),headers=reply['headers'])

with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=2,
                   http_client=httpx.Client(transport=httpx.MockTransport(send))) as client:
    values=body.copy()
    extra={'stream_options':values.pop('stream_options')} if 'stream_options' in body else {}
    response=client.responses.create(**values,extra_body=extra,extra_headers={'Idempotency-Key':wire['key']})
    if body['stream']:
        events=list(response)
        assert len(events)==10 and events[0].type=='response.created' and events[-1].type=='response.completed'
        assert events[0].response.id==events[-1].response.id
        assert ''.join(e.delta for e in events if e.type=='response.output_text.delta').strip()=='42'
        response=events[-1].response
    assert attempts==['0','1'] and response.status=='completed'
    assert response.output_text.strip()=='42'
    print(json.dumps(dict(sdk='python-'+openai.__version__,attempts=attempts,status=response.status,
                          id=response.id,text=response.output_text.strip())),flush=True)
