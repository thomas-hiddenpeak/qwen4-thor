"""Run one real SDK cancel and one status read in an in-memory transport."""
import asyncio
import json
from pathlib import Path
import sys
import warnings

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/serve_responses'))
from write_client import read_cancellation_status, read_cancellation_status_async, single_write_client

warnings.filterwarnings('ignore', category=DeprecationWarning)
cases = json.load(sys.stdin)


async def run(sync):
    results, sent = {}, []

    def handle(req):
        assert req.url.host == 'q4t.invalid' and not req.url.fragment and not req.content
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'), req.headers.get('idempotency-key')])
        assert len(sent) <= 2
        if len(sent) == 1 or case['fault'] == 'lost':
            raise httpx.ReadError('lost', request=req)
        wire = case.get('wire', json.dumps(case['reply'])).encode()
        return httpx.Response(case['fault'], content=wire, headers={
            'content-type': 'application/json', 'x-should-retry': 'true', 'location': '/v1/other'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, api_key='fixture', max_retries=2, base_url='https://q4t.invalid/gateway/v1')
    try:
        for case in cases:
            sent.clear()
            sdk = single_write_client(client)
            action, job, parent = case['group'], case['id'], case['parent']
            try:
                if action == 'batch':
                    response = sdk.batches.cancel(job)
                elif action == 'vector':
                    response = sdk.vector_stores.file_batches.cancel(job, vector_store_id=parent)
                elif action == 'thread':
                    response = sdk.beta.threads.runs.cancel(job, thread_id=parent)
                elif openai.__version__.startswith('2.'):
                    response = sdk.post(case['target'][3:], cast_to=object)
                else:
                    response = sdk.evals.runs.cancel(job, eval_id=parent)
                if not sync:
                    await response
                raise AssertionError('Expected dropped acknowledgement')
            except openai.APIConnectionError:
                assert len(sent) == 1
            try:
                result = (read_cancellation_status(client, case['target']) if sync else
                          await read_cancellation_status_async(client, case['target']))
            except openai.APIStatusError as exc:
                assert exc.status_code == case['fault']
                result = 'unknown'
            except openai.APIConnectionError:
                assert case['fault'] == 'lost'
                result = 'unknown'
            except ValueError:
                assert case['fault'] in (200, 202, 206)
                result = 'reject'
            assert len(sent) == 2 and transport.follow_redirects and client.max_retries == 2
            results[case['name']] = [sent.copy(), result]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
