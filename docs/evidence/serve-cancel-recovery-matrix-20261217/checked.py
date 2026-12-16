"""A real SDK cancel with retries enabled on the parent, isolated from all network I/O."""
import asyncio
import json
import sys
from urllib.parse import urlsplit

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0,sys.argv[1])
from tools.serve_responses import stream_client as reader


def run(row, asynchronous):
    seen=[]
    def handle(req):
        url=urlsplit(str(req.url))
        assert url.netloc=='q4t.invalid' and url.query in ('','beta=true')
        assert req.method=='POST' and url.path=='/v1/responses/'+row['id']+'/cancel'
        assert not req.content and 'idempotency-key' not in req.headers
        selector='responses_multi_agent=v1' in req.headers.get('openai-beta','')
        seen.append([req.method,url.path,req.headers.get('x-stainless-retry-count'),selector])
        assert len(seen)==1 and selector==row['selector']
        if row['raw'] is None:
            raise httpx.ReadError('dropped',request=req)
        headers={'content-type':'application/json'}
        if row['header'] is not None:
            headers['x-should-retry']=row['header']
        return httpx.Response(row['status'],content=row['raw'].encode(),headers=headers)
    mock=httpx.MockTransport(handle)
    opts=dict(api_key='offline',base_url='https://q4t.invalid/v1',max_retries=2)
    opts2=dict(response_id=row['id'],multi_agent=row['selector'])
    async def cancel():
        async with openai.AsyncOpenAI(**opts,http_client=httpx.AsyncClient(transport=mock)) as client:
            return await reader.cancel_background_response_async(client,row['body'],**opts2)
    try:
        if asynchronous:
            response=asyncio.run(cancel())
        else:
            with openai.OpenAI(**opts,http_client=httpx.Client(transport=mock)) as client:
                response=reader.cancel_background_response(client,row['body'],**opts2)
    except reader.ResponsePending as pending:
        assert pending.response_id==row['id']
        outcome=pending.status
    except reader.ResponseStreamProtocolError:
        outcome='invalid'
    except openai.APIStatusError as exc:
        assert exc.code==json.loads(row['raw'])['error']['code']
        outcome=exc.status_code
    except openai.APIConnectionError:
        assert row['raw'] is None
        outcome='lost'
    else:
        assert response.id==row['id']
        assert [p.model_dump(mode='json',by_alias=True,exclude_unset=True) for p in response.output]==json.loads(row['raw'])['output']
        outcome=response.status
    assert len(seen)==1 and outcome==row['expected'],(row['name'],seen,outcome)
    return dict(name=row['name'],mode='async' if asynchronous else 'sync',sent=seen,outcome=outcome)


rows=json.load(sys.stdin)
print(json.dumps(dict(sdk='python-'+openai.__version__,
                      cases=[run(row,mode) for mode in (False,True) for row in rows])))
