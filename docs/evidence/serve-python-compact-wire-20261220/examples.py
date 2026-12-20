"""Execute the guide examples as package imports, independently of the loose files."""
import asyncio
import importlib
import json
from pathlib import Path
import runpy
import sys

import openai

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
fixtures = runpy.run_path(str(HERE/'cases.py'))
tag = 'python-'+openai.__version__
rows = list(fixtures['cases'](tag, True))
guide = runpy.run_path(str(HERE/'example.py'))


async def check(sync):
    def dispatch(request):
        assert request.url.host == 'q4t.invalid'
        path = request.url.raw_path.decode()
        assert request.method == 'POST'
        first = not calls
        assert path == ('/v1/responses/compact'+suffix if first else '/v1/responses')
        assert json.loads(request.content) == (payload if first else resumed)
        calls.append(path)
        if first:
            return http.Response(status, content=content, headers=headers)
        return http.Response(200, json={'id': 'offline'})

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(dispatch), trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport)
    outcomes = {}
    try:
        for row, content, status, headers in rows:
            calls = []
            suffix = '?'+row['query'] if row['query'] else ''
            model, history = row['request']['model'], row['request']['input']
            payload = dict(model=model, input=history)
            if row['valid']:
                resumed = dict(model=model, input=row['window']['output']+[dict(role='user', content='Next?')])
            else:
                resumed = None
            args = sdk, model, history, 'Next?', bool(suffix)
            try:
                if sync:
                    answer = guide['continue_from_compact_window'](*args)
                else:
                    answer = await guide['continue_from_compact_window_async'](*args)
                assert row['valid'] and answer.id == 'offline'
            except ValueError:
                assert not row['valid']
            assert len(calls) == 1+row['valid']
            outcomes[row['key']] = calls
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return outcomes


print(json.dumps({'sync': asyncio.run(check(True)), 'async': asyncio.run(check(False))}))
