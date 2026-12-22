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
target = '/v1/chat/completions/audit'


def offsets(msg):
    point = msg['annotations'][1]['url_citation']
    return [int(point[k]) for k in ('start_index','end_index')]


def read(row,key):
    if key in ('plain','mixed','pages'):
        data = chat.load_json(row[key],exact_numbers=True)
        before = chat.dump_json(data)
        if key=='pages':
            messages = chat.restore_stored_messages(row['cid'],data,expected_count=6)
            i = 1
        else:
            messages,i = [data],0
        saved = chat.dump_json(messages)
        sent = chat.make_request(messages,[])['messages']
        assert chat.dump_json(data)==before and chat.dump_json(messages)==saved
        return offsets(sent[i])
    reply = (chat.read_json if key=='reply' else chat.read_sse)(io.BytesIO(row[key].encode()))
    sent = chat.make_request(chat.append_final([],reply),[])['messages']
    return offsets(sent[0])


async def run(sync):
    def send(req):
        called.append(req.method)
        assert req.url.host=='q4t.invalid' and req.url.path==target and not req.url.query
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
                for key in ('plain','mixed','pages','reply','sse'):
                    try:
                        values[key] = read(row,key)
                    except chat.ProtocolError as error:
                        values[key] = str(error)
            called = []
            original = deepcopy(body)
            try:
                method = reader.recover_stored_write if sync else reader.recover_stored_write_async
                pending = method(sdk,target,body,capabilities=caps,key='saved')
                reply = pending if sync else await pending
            except reader.ResponseStreamProtocolError as error:
                values['metadata'] = str(error)
            else:
                assert reply==json.loads(row['reply'])
                values['metadata'] = offsets(reply['choices'][0]['message'])
            assert original==body and called==['POST']
            outcomes[name] = values
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return outcomes


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
