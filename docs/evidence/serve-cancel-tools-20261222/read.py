"""Exercise Python sync and async cancellation, GET and subscription."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

root = Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)


async def run(sync):
    def send(req):
        assert req.url.host=='q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        query = [('beta','true')] if row['beta'] else []
        if mode=='cancel':
            assert req.method=='POST' and req.url.path=='/v1/responses/'+rid+'/cancel'
            assert req.content in (b'',b'{}')
        else:
            assert req.method=='GET' and req.url.path=='/v1/responses/'+rid
            query.extend(('include[]',k) for k in row['include'])
            if mode=='resume':
                query.append(('stream','true'))
        assert sorted(req.url.params.multi_items())==sorted(query)
        calls.append(req.method)
        return httpx.Response(200,content=row.get('wire',row['saved']).encode(),
            headers={'content-type':'text/event-stream' if mode=='resume' else 'application/json'})

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
                                                         http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in cases.items():
            rid,mode,body = row['id'],row['mode'],row['body']
            original = deepcopy(body)
            calls = []
            cursor = reader.ResponseStreamCursor(rid)
            params = dict(beta=row['beta'])
            if mode=='resume':
                params.update(cursor=cursor)
            else:
                params.update(response_id=rid)
            if mode!='cancel':
                params['retrieval_include'] = row['include']
            method = dict(cancel='cancel_background_response',get='retrieve_stored_response',
                          resume='resume_stored_response')[mode]
            call = getattr(reader,method+('' if sync else '_async'))
            try:
                reply = call(sdk,body,**params)
                result = reply if sync else await reply
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id==rid
                outcome = str(exc)
            else:
                outcome = result['status'] if isinstance(result,dict) else result.status
                assert outcome==json.loads(row['saved'])['status']
                if root.name=='new':
                    view = reader.CANCELLATION_INCLUDE if mode=='cancel' else row['include']
                    assert reader.response_client_calls(result,request=body,response_id=rid,
                                                        retrieval_include=view)==[]
            assert original==body
            results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
