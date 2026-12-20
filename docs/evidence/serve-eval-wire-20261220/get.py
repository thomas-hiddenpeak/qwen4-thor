"""Exercise typed SDK GETs and a real get_next_page() call on an in-memory transport."""
import asyncio
import importlib
import json
from pathlib import Path
import sys

import openai

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
import eval_client as reader
rows = json.load(sys.stdin)


async def exercise(sync):
    sent, results = [], {}

    def dispatch(request):
        assert request.url.host == 'q4t.invalid' and not request.content
        sent.append([request.method, request.url.raw_path.decode(), request.headers['x-stainless-retry-count']])
        if row['route'] == 'continuation' and len(sent) == 1:
            return http.Response(200, json=row['first'])
        return http.Response(row['status'], content=row['raw'], headers={'content-type':row['mime']})

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(dispatch), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport,
        max_retries=2, _strict_response_validation=True)
    try:
        scoped = getattr(reader, 'checked_eval_reads', lambda original: original)(client)
        api = scoped.evals.runs.with_raw_response
        page = reader.EvalPage if sync else reader.AsyncEvalPage
        for row in rows:
            sent.clear()
            detail = row['route'] == 'detail'
            try:
                call = (api.retrieve(row['key'], eval_id=row['parent']) if detail
                        else api.list(eval_id=row['parent']))
                raw = call if sync else await call
                value = raw.parse(to=reader.EvalRun if detail else page[reader.EvalRun])
                if row['route'] == 'continuation':
                    assert value.to_dict() == row['first']
                    follow = value.get_next_page()
                    value = follow if sync else await follow
                if row['result'] == 'ok':
                    assert value.to_dict() == row['reply']
                verdict = 'ok'
            except (openai.APIResponseValidationError, ValueError):
                verdict = 'reject'
            assert client.max_retries == 2
            results[row['name']] = [sent.copy(), verdict]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await exercise(True), async_=await exercise(False))))


asyncio.run(main())
