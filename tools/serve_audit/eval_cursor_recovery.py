"""Keep three strict SDK cursor pages alive while the test guardian changes engines."""
import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_responses.eval_client import AsyncEvalPage, EvalDefinition, EvalOutputItem, EvalRun


async def run(config):
    assert openai.__version__ == config['version'] and urlsplit(config['base']).hostname == '127.0.0.1'
    calls = []

    async def observe(response):
        req = response.request
        calls.append(dict(method=req.method, path=req.url.path, query=req.url.query.decode(),
                          id=response.headers['x-request-id'], status=response.status_code,
                          reply=json.loads(await response.aread())))

    def emit(phase):
        print(json.dumps(dict(phase=phase, sdk='python-' + openai.__version__, pid=os.getpid(),
                              calls=calls)), flush=True)
        calls.clear()

    async with AsyncExitStack() as stack:
        async def client(key):
            http = openai.DefaultAsyncHttpxClient(trust_env=False, event_hooks={'response': [observe]})
            return await stack.enter_async_context(openai.AsyncOpenAI(base_url=config['base'], api_key=key,
                http_client=http, max_retries=0, timeout=30, _strict_response_validation=True))

        owner, peer = await client(config['owner']), await client(config['peer'])
        eid, rid = config['eval_id'], config['run_id']
        api = owner.evals.runs
        requests = [(EvalDefinition, owner.evals.with_raw_response.list(limit=1, order='asc')),
                    (EvalRun, api.with_raw_response.list(eid, limit=2, status='completed', order='asc')),
                    (EvalOutputItem, api.output_items.with_raw_response.list(rid, eval_id=eid, limit=2, order='asc'))]
        pages = []
        for model, pending in requests:
            page = (await pending).parse(to=AsyncEvalPage[model])
            assert page.has_next_page() and page.to_dict() == calls[-1]['reply']
            pages.append(page)
        emit('primary')
        assert sys.stdin.readline().strip() == 'resume'
        for page in pages:
            following = await page.get_next_page()
            assert not following.has_next_page() and following.to_dict() == calls[-1]['reply']
        item_id = following.last_id
        raw = await api.output_items.with_raw_response.retrieve(item_id, eval_id=eid, run_id=rid)
        assert raw.parse(to=EvalOutputItem).to_dict() == following.data[-1].to_dict() == calls[-1]['reply']
        try:
            await peer.evals.runs.retrieve(rid, eval_id=eid)
        except openai.NotFoundError as error:
            assert error.status_code == 404 and error.code == 'object_not_found'
        else:
            raise AssertionError('A second customer could read the stored Run')
        if config['independent_chat']:
            answer = await peer.chat.completions.create(model=config['model'], temperature=0, max_tokens=48,
                extra_body={'reasoning_effort': 'none'}, messages=[{'role': 'user', 'content':
                'Two project files have 17 and 25 bytes. How many bytes total? Return only the integer.'}])
            assert answer.choices[0].message.content.strip() == '42'
        emit('fallback')


if __name__ == '__main__':
    asyncio.run(run(json.loads(sys.stdin.readline())))
