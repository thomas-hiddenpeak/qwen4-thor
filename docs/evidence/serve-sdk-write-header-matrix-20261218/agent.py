"""Use real Python clients without network access. Drop the first transport reply."""
import asyncio
from hashlib import sha256
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

plan=json.load(sys.stdin)
assert plan['sdk']=='python-'+openai.__version__


async def exercise(case, sync):
    sent=[]
    def post(request):
        assert request.method=='POST' and str(request.url)=='https://q4t.invalid'+case['path']
        assert request.headers.get_list('openai-beta')==['agents=v1']
        keys=request.headers.get_list('idempotency-key')
        assert keys==([case['key']] if case['key'] else [])
        assert json.loads(request.content)==case['body']
        count=request.headers.get_list('x-stainless-retry-count')
        assert count==[str(len(sent))] and len(sent)<2
        sent.append(dict(count=count[0],key=case['key'],path=request.url.path,
                         body_sha256=sha256(request.content).hexdigest()))
        if len(sent)==1:
            raise httpx.ReadError('first response lost',request=request)
        headers={'Content-Type':'application/json'}
        if case['status']==409:headers['X-Should-Retry']='false'
        return httpx.Response(case['status'],headers=headers,content=case['reply'].encode())

    async def send(request):return post(request)

    transport=httpx.MockTransport(post if sync else send)
    peer=(httpx.Client if sync else httpx.AsyncClient)(transport=transport,trust_env=False)
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',
        base_url='https://q4t.invalid/v1',max_retries=2,http_client=peer)
    body=case['body']
    key={'idempotency_key':case['key']} if case['key'] else {}
    try:
        if plan['access']=='generic':
            headers={'OpenAI-Beta':'agents=v1'}
            if key:headers['Idempotency-Key']=case['key']
            answer=client.post(case['path'][3:],options={'headers':headers},body=body,
                               cast_to=type(None) if case['status']==202 else object)
        else:
            agents=client.beta.agents
            if case['name']=='prewarm':
                answer=agents.environments.create(**body,**key)
            elif case['name']=='create':
                answer=agents.sessions.create(**body)
            elif case['name']=='update':
                answer=agents.sessions.update(plan['session'],**body)
            else:
                answer=agents.sessions.events.create(plan['session'],**body,**key)
        if not sync:answer=await answer
        if case['status']==201:
            obj=answer if isinstance(answer,dict) else answer.to_dict()
            assert obj['id']==json.loads(case['reply'])['id']
            outcome='201/'+obj['id']
        else:
            assert case['status']==202 and answer is None
            outcome='202/accepted'
    except openai.APIStatusError as err:
        assert err.status_code==case['status']==409 and err.code=='stored_write_outcome_unknown'
        outcome='409/'+err.code
    finally:
        if sync:client.close()
        else:await client.close()
    assert len(sent)==2 and sent[1]==dict(sent[0],count='1')
    return dict(attempts=sent,outcome=outcome)


async def main():
    result={}
    for sync in (True,False):
        mode='sync' if sync else 'async'
        result[mode]={}
        for case in plan['cases']:
            result[mode][case['name']]=await exercise(case,sync)
    print(json.dumps(dict(version=openai.__version__,access=plan['access'],reports=result)))


asyncio.run(main())
