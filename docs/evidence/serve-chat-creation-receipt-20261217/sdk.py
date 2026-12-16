"""Drop a successful Chat reply before the SDK sees it, then read its native retry."""
import json
import openai
try:
    import httpx2 as httpx
except ImportError:
    import httpx

body=json.loads(input())
attempts=[]
def send(request):
    assert request.method=='POST' and str(request.url)=='https://q4t.invalid/v1/chat/completions'
    count=request.headers.get('x-stainless-retry-count')
    assert json.loads(request.content)==body
    attempts.append(count)
    print(json.dumps(dict(key=request.headers['idempotency-key'],retry=count,body=request.content.decode(),
                          path='/v1/chat/completions')),flush=True)
    reply=json.loads(input())
    if reply.get('lost'):
        raise httpx.ReadError('test transport suppressed first response',request=request)
    return httpx.Response(reply['status'],content=reply['body'].encode(),headers=reply['headers'])

with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=2,
                   http_client=httpx.Client(transport=httpx.MockTransport(send))) as client:
    standard={'model','messages','store','stream','stream_options','temperature','seed','max_tokens'}
    response=client.chat.completions.create(**{k:v for k,v in body.items() if k in standard},
        extra_body={k:v for k,v in body.items() if k not in standard},
        extra_headers={'Idempotency-Key':'receipt-python'})
    if body.get('stream'):
        events=list(response)
        assert len({c.id for c in events})==1
        choices=[x for e in events for x in e.choices]
        assert [x.finish_reason for x in choices if x.finish_reason]==['stop']
        identifier=events[0].id
        text=''.join(x.delta.content or '' for x in choices)
        usage=events[-1].usage
    else:
        assert response.choices[0].finish_reason=='stop'
        text=response.choices[0].message.content
        identifier=response.id
        usage=response.usage
    assert attempts==['0','1'] and text.strip()=='42' and usage.completion_tokens>0
    print(json.dumps(dict(sdk='python-'+openai.__version__,attempts=attempts,status='completed',
                          id=identifier,text=text.strip())),flush=True)
