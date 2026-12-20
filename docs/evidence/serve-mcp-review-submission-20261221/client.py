"""Generated SDK writes and real reader entry points on an isolated transport."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
sys.path.append(str(Path(__file__).resolve().parents[3]/'tools/serve_responses'))
import stream_client as api
from write_client import single_write_client

data = json.load(sys.stdin)


async def run(sync):
    sent, results = [], {}
    def handle(req):
        assert req.url.host=='q4t.invalid'
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        if len(sent)==1:
            return httpx.Response(200,json=row['prior'])
        if len(sent)==2:
            raise httpx.ReadError('lost after POST',request=req)
        assert len(sent)==3
        reply = row['reply']
        if isinstance(reply,str):
            return httpx.Response(200,headers={'content-type':'text/event-stream'},content=reply.encode())
        return httpx.Response(row.get('status',200),json=reply,headers={'x-should-retry':'true'})

    async def call(fn,*args,**kw):
        if sync:
            return fn(*args,**kw)
        return await getattr(api,fn.__name__+'_async')(*args,**kw)

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle),trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
        max_retries=1,http_client=transport)
    try:
        for name,row in data['rows'].items():
            if not row.get('inspect') and not hasattr(api,'response_mcp_decisions'):
                continue
            for beta in (False, True):
                label = ('beta-' if beta else '')+name
                sent.clear()
                key = 'lookup-'+label
                parent = row['prior']['id']
                try:
                    prior = await call(api.retrieve_stored_response,client,row['original'],response_id=parent,beta=beta)
                except api.ResponseStreamProtocolError as e:
                    assert row.get('inspect') and 'already has a receipt' in str(e)
                    results[label] = ['consumed',sent.copy(),None]
                    continue
                if row.get('inspect'):
                    results[label] = ['distinct',sent.copy(),None]
                    continue
                try:
                    built = api.response_mcp_decisions(prior,row['review'],request=row['original'],
                                                       response_id=parent,retrieval_include=[])
                except api.ResponseStreamProtocolError:
                    results[label] = ['local',sent.copy(),None]
                    continue
                assert built['mcp_approval_requests']==[row['review'][0]['proposal']]
                assert built['input']==row['body']['input']
                reviewed = dict(mcp_approval_requests=built['mcp_approval_requests'])
                body = dict(row['body'],input=built['input'])
                once = single_write_client(client)
                named = beta and getattr(getattr(once,'beta',None),'responses',None)
                options = dict(extra_body=body,extra_headers={'Idempotency-Key':key})
                if 'stream' in body:
                    options['stream'] = body['stream']
                if beta and not named:
                    options['extra_query'] = dict(beta='true')
                try:
                    op = (named or once.responses).create(**options)
                    if not sync:
                        await op
                    raise AssertionError('write succeeded')
                except openai.APIConnectionError:
                    assert len(sent)==2
                try:
                    reply = await call(api.recover_stored_response,client,body,beta=beta,
                                       key=key,capabilities=data['capabilities'],**reviewed)
                    assert reply.id==row['rid'] and reply.status=='completed'
                    item = reply.output[0]
                    stage = 'approved' if item.status=='completed' else 'denied'
                    if stage=='denied':
                        assert api._field(item.error,'content')['code']=='mcp_approval_denied'
                    value = [reply.id,item.approval_request_id,item.arguments,item.status]
                except api.ResponseStreamProtocolError:
                    stage,value = 'protocol',None
                except openai.APIStatusError as e:
                    assert e.status_code==row['status']
                    stage,value = e.code,None
                assert client.max_retries==1
                results[label] = [stage,sent.copy(),value]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
