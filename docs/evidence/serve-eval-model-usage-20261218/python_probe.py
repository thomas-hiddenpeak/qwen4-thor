"""Mirror named SDK read methods and the direct, keyed, one-shot POST."""
import asyncio
import importlib
import json
from pathlib import Path
import sys
import openai
import pydantic

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import eval_client as reader
fixture = json.load(sys.stdin)


async def run(sync):
    sent = []
    results = []

    def handle(request):
        sent.append([request.method, request.url.raw_path.decode(), request.headers.get('x-stainless-retry-count')])
        if request.method == 'POST':
            assert request.headers.get('idempotency-key') == fixture['key']
            assert json.loads(request.content) == dict(fixture['request'], q4t_replay_only=True)
        return http.Response(200, json=body)

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(handle),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=0,
        _strict_response_validation=True)
    try:
        for case in fixture['rows']:
            sent.clear()
            run = case['run']
            parent, key, route = run['eval_id'], run['id'], case['route']
            path = '/v1/evals/'+parent+'/runs'
            body = (dict(object='list', data=[run], first_id=key,last_id=key,has_more=False)
                    if route=='list' else run)
            is_item = run['object']=='eval.run.output_item'
            api = sdk.evals.runs
            params = dict(eval_id=parent)
            model = reader.EvalRun
            if is_item:
                path += '/'+run['run_id']+'/output_items'
                api = api.output_items
                params.update(run_id=run['run_id'])
                model = reader.EvalOutputItem
            if route=='detail':
                path += '/'+key
            try:
                if route=='lookup':
                    fn = reader.recover_eval_write if sync else reader.recover_eval_write_async
                    task = fn(sdk, path, fixture['request'], key=fixture['key'], capabilities=fixture['caps'])
                    value = task if sync else await task
                else:
                    api = api.with_raw_response
                    call = api.list(**params) if route=='list' else api.retrieve(key,**params)
                    raw = call if sync else await call
                    page = reader.EvalPage if sync else reader.AsyncEvalPage
                    value = raw.parse(to=model if route=='detail' else page[model])
                outcome = 'same' if value.to_dict()==body else 'altered'
            except (openai.APIResponseValidationError,pydantic.ValidationError):
                outcome = 'rejected'
            assert sent==[['POST' if route=='lookup' else 'GET',path,'0']], (sent,case['name'])
            results.append([case['name'],outcome])
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await run(True), async_=await run(False))))


asyncio.run(main())
