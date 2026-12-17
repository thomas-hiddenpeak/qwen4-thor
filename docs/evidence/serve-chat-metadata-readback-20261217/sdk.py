import asyncio,json,sys
from pathlib import Path
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
import stream_client as reader

data=json.load(sys.stdin)
caps=data['capabilities']
sent=[]
def send(request):
    assert request.url.host=='q4t.invalid'
    assert request.headers['authorization']=='Bearer fixture'
    key=request.headers['idempotency-key']
    target=request.url.raw_path.decode()
    body=json.loads(request.content)
    retry=request.headers.get('x-stainless-retry-count')
    sent.append((request.method,target,key,retry,body))
    if row['status']==0:
        raise httpx.ReadError('response lost',request=request)
    return httpx.Response(row['status'],json=row['reply'])

async def check(client,mode):
    global row
    result=[]
    for row in data['rows']:
        start=len(sent)
        options=dict(key=row['key'],capabilities=caps)
        args=client,row['path'],row['body']
        try:
            value=(reader.recover_stored_write(*args,**options) if mode=='sync' else
                   await reader.recover_stored_write_async(*args,**options))
            assert value==row['reply']
            outcome='ok'
        except reader.ResponseStreamProtocolError:
            outcome='protocol'
        except openai.APIStatusError as e:
            assert e.status_code==row['status']
            outcome=e.code
        except openai.APIConnectionError:
            outcome='disconnect'
        calls=sent[start:]
        expected=[('POST',row['path'],row['key'],'0',dict(row['body'],q4t_replay_only=True))]
        assert calls==(expected if row['send'] else []),(row['name'],[(x[1],x[3]) for x in calls])
        assert outcome==row['expect'],(mode,row['name'],outcome)
        result.append([row['name'],outcome,len(calls)])
    return result

options=dict(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=2)
async def main():
    with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send)),**options) as client:
        sync=await check(client,'sync')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(send)),**options) as client:
        other=await check(client,'async')
    print(json.dumps(dict(sdk='python-'+openai.__version__,cases={'sync':sync,'async':other})))
asyncio.run(main())
