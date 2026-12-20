"""Exercise the installed Python SDK through an in-memory transport."""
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
sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
import stream_client as reader
fixture=json.load(sys.stdin)
bound = sys.argv[2] == "bound"
sent, results=[], []


def send(req):
    assert req.url.host=='q4t.invalid' and req.method=='POST'
    assert req.url.raw_path.decode()=='/gateway'+case['target']
    assert req.headers['x-stainless-retry-count']=='0'
    assert req.headers['idempotency-key']==case['key']
    assert json.loads(req.content)==dict(original,q4t_replay_only=True)
    sent.append(req.method)
    return httpx.Response(200,json=case['reply'])


async def check(client, mode):
    global case,original
    call=reader.recover_stored_write if mode=='sync' else reader.recover_stored_write_async
    for case in fixture['rows']:
        sent.clear()
        original=deepcopy(case['body'])
        if not bound and not case["posts"]:
            continue
        saved = deepcopy(case["local"])
        context = dict(stored_message_items=case["local"]) if bound else {}
        if case.get("tools"):
            context["stored_tool_items"] = case["tools"]
        try:
            actual=call(client,case['target'],case['body'],key=case['key'],capabilities=fixture['writes'], **context)
            if mode=='async':actual=await actual
            assert actual==case['reply']
            result=True
        except reader.ResponseStreamProtocolError:
            result=False
        assert sent == ['POST'] * case['posts'] and original==case['body'] and client.max_retries==2, (case["name"], sent, case["posts"], bound)
        assert saved == case["local"]
        results.append([mode,case['name'],result,len(sent)])


async def main():
    args=dict(api_key='fixture',max_retries=2,base_url='https://q4t.invalid/gateway/v1')
    opts=dict(transport=httpx.MockTransport(send),follow_redirects=True)
    with openai.OpenAI(http_client=httpx.Client(**opts),**args) as client:
        await check(client,'sync')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(**opts),**args) as client:
        await check(client,'async')
    print(json.dumps({'python-'+openai.__version__:results}))


asyncio.run(main())
