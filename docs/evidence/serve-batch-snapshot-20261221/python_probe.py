"""Run the Python SDK with its actual request builder and a memory-only transport."""
import asyncio
from base64 import b64decode
from copy import deepcopy
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.write_client import read_batch_snapshot, read_batch_snapshot_async
from tools.serve_responses.batch_results import index_batch_results

cases = json.load(sys.stdin)


async def exercise(sync):
    output = {}
    sent = []
    def dispatch(req):
        number = len(sent)
        sent.append([req.method,req.url.host,req.url.raw_path.decode(),
                     req.headers.get('x-stainless-retry-count'),req.headers.get('idempotency-key'),len(req.content)])
        reply = case['replies'][number]
        if reply['code']=='lost':
            raise httpx.ReadError('lost',request=req)
        return httpx.Response(reply['code'],content=reply['raw'].encode(),
            headers={'location':'/other','x-should-retry':'true','content-type':'application/json',**reply['headers']})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(dispatch),follow_redirects=True,trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/snapshot/v1',http_client=transport,max_retries=2)
    try:
        for name,case in cases.items():
            sent.clear()
            request = deepcopy(case['request'])
            value = None
            try:
                read = read_batch_snapshot if sync else read_batch_snapshot_async
                result = read(client,request,batch_id=case['batch_id'])
                value = result if sync else await result
                outcome = 'accept'
            except openai.APIConnectionError:
                outcome = 'lost'
            except openai.APIStatusError as e:
                assert e.response.json()['error']['code']=='controlled_error'
                outcome = str(e.status_code)
            except ValueError:
                outcome = 'reject'
            assert request==case['request'] and client.max_retries==2 and transport.follow_redirects
            assert sent==[['GET','q4t.invalid',path,'0',None,0] for path in case['targets']],(name,sent)
            assert outcome==case['expected'] and value==case.get('value'),(name,outcome)
            row = dict(outcome=outcome,paths=[v[2] for v in sent])
            if value is not None and 'index' in case:
                files = [dict(file=f,chunks=b64decode(case['chunks'][f['id']])) for f in value['files']]
                row['index'] = index_batch_results(value['batch'],request=request,batch_id=case['batch_id'],
                    input_bytes=b64decode(case['input']),files=files)
            output[name] = row
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return output


async def main():
    print(json.dumps(dict(version=openai.__version__,sync=await exercise(True),async_=await exercise(False))))


asyncio.run(main())
