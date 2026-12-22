"""Pure reader checks and a single marked metadata receipt per Python SDK fixture."""
import asyncio
from copy import deepcopy
from pathlib import Path
import io
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.examples import chat_client as chat
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)
caps = dict(application_state=dict(stored_write_receipts=dict(
    header='Idempotency-Key',match='same_client_key_target_and_body',
    lookup_field='q4t_replay_only',lookup_value=True,missing_receipt='stored_write_outcome_unknown',
    post_paths=['/v1/chat/completions/{completion_id}'])))
body = dict(metadata=dict(topic='audit'))
target = '/v1/chat/completions/'


def read(row,key):
    data = io.BytesIO(row[key].encode())
    reply = (chat.read_json if key=='reply' else chat.read_sse)(data)
    if row['tool']:
        call = row['tool'][0]
        assert reply.message['tool_calls']==row['tool']
        sent = chat.append_tool_results([],reply,{call['id']:'fixture'})
        assert sent[0]['tool_calls']==row['tool'] and sent[1]['tool_call_id']==call['id']
    if row['family'] in ('content','refusal'):
        token = reply.logprobs[row['family']][0]
        assert token['logprob']==token['top_logprobs'][0]['logprob']==-0.1234567890123456
        assert token['bytes']==token['top_logprobs'][0]['bytes']==[65]
    assert reply.usage['total_tokens']==453 and reply.created==1794101918
    return True


async def run(sync):
    def send(req):
        called.append(req.method)
        assert req.url.host=='q4t.invalid' and req.url.path==target+row['id'] and not req.url.query
        assert req.headers['x-stainless-retry-count']=='0' and req.headers['idempotency-key']=='saved'
        assert json.loads(req.content)==dict(body,q4t_replay_only=True)
        return httpx.Response(200,content=row['reply'].encode(),headers={'content-type':'application/json'})

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=http,max_retries=2)
    outcomes = {}
    try:
        for name,row in cases.items():
            values = {}
            if sync:
                for key in (('reply','sse') if row['reply'] else ('sse',)):
                    try:
                        values[key] = read(row,key)
                    except chat.ProtocolError as error:
                        values[key] = str(error)
            if row['reply'] is None:
                outcomes[name] = values
                continue
            called = []
            original = deepcopy(body)
            try:
                method = reader.recover_stored_write if sync else reader.recover_stored_write_async
                pending = method(sdk,target+row["id"],body,capabilities=caps,key='saved')
                reply = pending if sync else await pending
            except reader.ResponseStreamProtocolError as error:
                values['metadata'] = str(error)
            else:
                assert reply==json.loads(row['reply'])
                values['metadata'] = True
            assert original==body and called==['POST']
            outcomes[name] = values
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return outcomes


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
