"""Read four original responses through a local SDK transport. Keep raw data private."""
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

assert __debug__
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader

rows, history, current = json.load(sys.stdin)


async def run(sync):
    seen = []
    def send(req):
        assert req.url.host=='q4t.invalid' and req.url.path=='/v1/responses' and not req.url.query
        assert req.method=='POST' and req.headers['x-stainless-retry-count']=='0'
        assert json.loads(req.content)==body and key not in seen
        seen.append(key)
        return httpx.Response(200,content=raw.encode(),headers={'content-type':'application/json'})

    http = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send),trust_env=False,follow_redirects=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=0)
    observed = {}
    try:
        for key,(body,raw) in rows.items():
            value = sdk.responses.create(**body)
            if not sync:
                value = await value
            opts = dict(request=body,response_id=json.loads(raw)['id'],tool_history=history[key])
            if key in ('first','second'):
                call, = reader.response_client_calls(value,**opts)
                assert call.name=='read'
                path = json.loads(call.arguments)['path']
                assert path==('release.csv' if key=='first' else 'ack')
                next_body = rows['second' if key=='first' else 'stored'][0]
                results = {call.call_id:next_body['input'][0]['output']}
                try:
                    outputs = reader.response_tool_outputs(value,results,**opts)
                except reader.ResponseStreamProtocolError as exc:
                    assert not current and key=='second' and str(exc)=='Missing original program declaration'
                    observed[key] = 'missing'
                else:
                    assert outputs==next_body['input']
                    assert reader.verified_response_tool_submission(value,results,next_body,**opts)==next_body
                    observed[key] = path
            else:
                assert json.loads(reader.response_structured_text(value,**opts))==dict(declared=219)
                observed[key] = 219
        assert seen==list(rows)
        return observed
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
