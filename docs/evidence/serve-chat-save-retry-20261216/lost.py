"""Offline transport loss followed by a separate read with a new SDK client."""
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

base='https://q4t.invalid/v1'
data=json.load(sys.stdin)
rows=[]
for stream in (False,True):
    for retries, available in [(1,True),(0,True),(0,False)]:
        requests=[]
        def send(request):
            method=request.method
            route='/chat/completions'
            if method=='POST':
                assert str(request.url)==base+route
                body=json.loads(request.content)
                assert body['store'] and body['stream']==stream and body['request_id']==data['id']
                assert body['cancel_token']=='a'*64 and body['messages']==data['messages']
                requests.append([method,request.headers['x-stainless-retry-count']])
                raise httpx.ReadError('lost before headers',request=request)
            assert method=='GET' and str(request.url)==base+route+'/'+data['id']
            requests.append([method,request.headers.get('x-stainless-retry-count')])
            raw=data['detail' if available else 'absent']
            return httpx.Response(200 if available else 404,content=raw.encode(),
                                  headers={'Content-Type':'application/json'})

        def new_client():
            return openai.OpenAI(max_retries=1,api_key='fixture',base_url=base,
                http_client=httpx.Client(transport=httpx.MockTransport(send)))

        with new_client() as client:
            try:
                client.with_options(max_retries=retries).chat.completions.create(
                    model=data['model'],messages=data['messages'],stream=stream,store=True,
                    extra_body={'request_id':data['id'],'cancel_token':'a'*64})
            except openai.APIConnectionError:
                pass
            else:
                raise AssertionError('Missing failure')
        with new_client() as reader:
            try:
                result=reader.with_options(max_retries=0).chat.completions.retrieve(data['id'])
                assert result.id==data['id'] and result.model==data['model']
                outcome=result.choices[0].message.content
            except openai.NotFoundError:
                outcome=None
        rows.append(dict(stream=stream,retries=retries,available=available,requests=requests,outcome=outcome))
print(json.dumps(dict(sdk='python-'+openai.__version__,rows=rows)))
