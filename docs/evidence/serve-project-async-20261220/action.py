"""One asynchronous Python action. Simulate process loss only after a real I/O."""
import asyncio
import json
import os
from pathlib import Path
import ssl
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.examples import response_project_receipt as app

config = json.load(sys.stdin)
directory = Path(config['path'])
action = config['action']
requests = []


def emit(**entry):
    print(json.dumps(dict(pid=os.getpid(), sdk='python-'+openai.__version__, **entry)), flush=True)


async def send(req):
    assert len(requests) < config['allowance']
    assert req.headers['x-stainless-retry-count'] == '0'
    assert str(req.url).startswith(config['url']+'/responses')
    assert req.url.query == (b'beta=true' if config['settings']['beta'] else b'')
    assert 'OpenAI-Beta' not in req.headers
    requests.append(req.method)
    emit(method=req.method, path=req.url.raw_path.decode(), key=req.headers.get('idempotency-key'),
         body=json.loads(req.content) if req.method == 'POST' else None, retries=0)


async def headers(reply):
    assert reply.status_code == 200 and not reply.is_stream_consumed
    emit(http=reply.status_code, mime=reply.headers['content-type'])
    if action == 'drop':
        os._exit(74)


def save(path, value):
    original(path, value)
    if action == 'cut' and path.name == 'answer-id':
        emit(cut=value['id'])
        os._exit(74)


async def main():
    opts = dict(trust_env=False, follow_redirects=False,
                verify=ssl.create_default_context(cafile=config['ca']),
                event_hooks={'request': [send], 'response': [headers]})
    async with openai.AsyncOpenAI(base_url=config['url'], api_key=config['token'],
                                  max_retries=2, timeout=25,
                                  http_client=httpx.AsyncClient(**opts)) as client:
        job = app.ResponsesReleaseLookup(directory, client, **config['settings'])
        try:
            method = job.start_async if action == 'drop' else job.resume_async
            proof = await method(capabilities=config['caps'])
        except app.responses.ResponsePending as exc:
            emit(pending=exc.status, rid=exc.response_id)
        else:
            emit(proof=proof)


original = app._save
app._save = save
asyncio.run(main())
