"""Check a real stored audio reply with unmodified sync and async SDK parsing."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0,str(Path(sys.argv[1])/'tools/examples'))
from chat_client import restore_stored_messages, ProtocolError
fixture=json.load(sys.stdin)
sent,results=[],[]
request_id=fixture['id']


def send(req):
    assert req.url.host=='q4t.invalid' and req.method=='GET'
    assert req.url.path=='/v1/chat/completions/'+request_id+'/messages'
    assert req.headers['x-stainless-retry-count']=='0'
    sent.append(req.method)
    return httpx.Response(case['status'],json=case['wire'])


async def check(client, mode):
    global case
    for case in fixture['rows']:
        sent.clear()
        try:
            page=client.chat.completions.messages.list(request_id)
            if mode=='async':
                page=await page
            parsed=page.model_dump(exclude_unset=True)
            assert parsed==case['wire'],(case['label'],list(parsed))
            messages=restore_stored_messages(request_id,[parsed],expected_count=1)
            assert messages==case['messages']
            result='accepted'
        except ProtocolError:
            result='invalid'
        except openai.NotFoundError:
            result='not_found'
        assert sent==['GET']
        results.append([mode,case['label'],result,len(sent)])


async def main():
    args=dict(api_key='fixture',max_retries=0,base_url='https://q4t.invalid/v1')
    opts=dict(transport=httpx.MockTransport(send),follow_redirects=False)
    with openai.OpenAI(http_client=httpx.Client(**opts),**args) as client:
        await check(client,'sync')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(**opts),**args) as client:
        await check(client,'async')
    print(json.dumps({'python-'+openai.__version__:results}))


asyncio.run(main())
