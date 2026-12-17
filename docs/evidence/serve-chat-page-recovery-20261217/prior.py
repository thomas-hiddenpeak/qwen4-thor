"""Observe the original OpenAI / AsyncOpenAI retry defaults on q4t page pressure."""
import asyncio, json, sys, gzip
from pathlib import Path
from unittest.mock import patch

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.append(sys.argv[1])
root = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
sys.path[:0] = [str(Path(sys.argv[2]).resolve()), str(root)]
from tools.serve_chat_storage.python_client import (
    restore_stored_history, restore_stored_history_async, stored_messages_validator)

sample = json.load(gzip.open(root/'docs/evidence/serve-dense-chat-page-20261217/wire.json.gz'))
cid = json.loads(sample['create.wire'])['id']
validator = stored_messages_validator(root/'docs/serve-application-v1.schema.json')
calls = {'sync': [], 'async': []}

def send(req, mode='sync'):
    assert req.method == 'GET' and req.url.path == f'/v1/chat/completions/{cid}/messages'
    calls[mode].append(dict(req.url.params))
    return httpx.Response(503, headers={'Content-Type':'application/json'}, content=sample['denied.wire'])

async def fetch(req):
    return send(req, 'async')

async def test():
    opts = dict(base_url='https://q4t.invalid/v1', api_key='mock')
    async with openai.AsyncOpenAI(**opts, http_client=httpx.AsyncClient(transport=httpx.MockTransport(fetch))) as c:
        try:
            await restore_stored_history_async(c, cid, validator=validator)
        except openai.APIStatusError as error:
            assert error.status_code==503 and error.code=='chat_page_memory_exhausted'
        else:
            raise AssertionError('missing rejection')
    with openai.OpenAI(**opts, http_client=httpx.Client(transport=httpx.MockTransport(send))) as c:
        try:
            restore_stored_history(c, cid, validator=validator)
        except openai.APIStatusError as error:
            assert error.status_code==503 and error.code=='chat_page_memory_exhausted'
        else:
            raise AssertionError('missing rejection')
asyncio.run(test())
print(json.dumps({openai.__version__:calls}))
