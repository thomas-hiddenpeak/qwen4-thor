"""One direct SDK write per sample. No live transport."""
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

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import write_client as helper
fixture=json.load(sys.stdin)
before=sys.argv[2]=='before'


async def exercise(sync):
    sent=[]
    results=[]

    def dispatch(req):
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get('x-stainless-retry-count'),
                     req.headers.get('idempotency-key'),json.loads(req.content)])
        if case['code']=='lost':
            raise httpx.ReadError('lost response',request=req)
        return httpx.Response(case['code'],json=case['reply'],
                              headers={'location':'/elsewhere','x-should-retry':'true'})

    transport=(httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(dispatch),follow_redirects=True,trust_env=False)
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/receipt/v1',http_client=transport,max_retries=2)
    try:
        for case in fixture['rows']:
            sent.clear()
            original=deepcopy(case['body'])
            key=fixture['key']
            error=None
            try:
                if before:
                    task=helper.single_write_client(client).batches.create(**original,
                        extra_body={'q4t_replay_only':True},extra_headers={'Idempotency-Key':key})
                else:
                    recover=helper.recover_batch_write if sync else helper.recover_batch_write_async
                    task=recover(client,original,key=key,capabilities=fixture['capabilities'])
                result=task if sync else await task
                if not before:
                    assert result==case['reply']
                verdict='accept'
            except openai.APIStatusError as exc:
                verdict=str(exc.status_code)
                error=exc.response.json()['error']['code']
            except openai.APIConnectionError:
                verdict='lost'
            except (TypeError,ValueError) as exc:
                verdict='reject' if sent else 'unsupported'
                if not before:
                    assert isinstance(exc,ValueError) and str(exc)=='Inconsistent Batch creation receipt', (case['name'],str(exc))
            assert original==case['body'] and client.max_retries==2 and transport.follow_redirects
            if verdict=='unsupported':
                assert before and case['name']=='control/nested'
            else:
                assert sent==[['POST','/receipt/v1/batches','0',key,dict(case['body'],q4t_replay_only=True)]], (case['name'],sent)
            if not before:
                assert verdict==case['expected'],(case['name'],verdict)
            if verdict=='409':
                assert error==case['reply']['error']['code']
            results.append([case['name'],verdict,len(sent),sent[0][2] if sent else None,error])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__,sync=await exercise(True),async_=await exercise(False))))


asyncio.run(main())
