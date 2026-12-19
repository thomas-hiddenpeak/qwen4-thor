"""Probe only transport behavior, with synthetic payloads and an in-memory HTTP client."""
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

sys.path.insert(0, str(Path(sys.argv[1])/'tools/serve_responses'))
from write_client import single_write_client

warnings.filterwarnings('ignore', category=DeprecationWarning)
text = dict(input='42', model='q4t')
file = ('fixture.wav', b'fixture', 'audio/wav')
decision = dict(text, questions=[dict(type='predicate', name='check', instructions='True?')])
calls = {
    'speech': lambda c: c.audio.speech.create(**text, voice='alloy'),
    'transcriptions': lambda c: c.audio.transcriptions.create(model='q4t', file=file),
    'translations': lambda c: c.audio.translations.create(model='q4t', file=file),
    'batch': lambda c: c.batches.cancel('batch_a'),
    'chatkit': lambda c: c.beta.chatkit.sessions.cancel('session_a'),
    'completions': lambda c: c.completions.create(prompt='42', model='q4t'),
    'decisions': lambda c: c.decisions.create(**decision),
    'embeddings': lambda c: c.embeddings.create(**text),
    'evals': lambda c: c.evals.runs.cancel('run_a', eval_id='eval_a'),
    'moderations': lambda c: c.moderations.create(**text),
    'compact': lambda c: c.responses.compact(**text),
    'count': lambda c: c.responses.input_tokens.count(**text),
    'thread': lambda c: c.beta.threads.runs.cancel('run_a', thread_id='thread_a'),
    'cancel': lambda c: c.uploads.cancel('upload_a'),
    'complete': lambda c: c.uploads.complete('upload_a', part_ids=['part_a']),
    'vector': lambda c: c.vector_stores.file_batches.cancel('batch_a', vector_store_id='vs_a'),
    'search': lambda c: c.vector_stores.search('vs_a', query='42'),
}
generic = {}
if openai.__version__.startswith('2.'):
    generic = dict(decisions=('/decisions', decision), evals=('/evals/eval_a/runs/run_a/cancel', None))
if openai.__version__ == '2.8.1':
    generic['compact'] = ('/responses/compact', text)


async def run(sync):
    results, sent = [], []

    def handle(req):
        assert req.url.host == 'q4t.invalid' and not req.url.fragment
        data = req.content
        if action in ('transcriptions', 'translations'):
            assert req.headers['content-type'].startswith('multipart/form-data;')
            assert b'fixture.wav' in data and b'fixture' in data and b'q4t' in data
            payload = 'multipart'
        else:
            payload = json.loads(data) if data else None
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'), req.headers.get('idempotency-key'), payload])
        assert len(sent) == 1
        if fault == 'lost':
            raise httpx.ReadError('lost', request=req)
        return httpx.Response(fault, json={'error': {'code': 'offline'}},
                              headers={'x-should-retry': 'true', 'location': '/v1/other'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, api_key='fixture', max_retries=2, base_url='https://q4t.invalid/gateway/v1')
    try:
        for action, call in calls.items():
            for fault in (307, 503, 'lost'):
                sent.clear()
                sdk = single_write_client(client)
                try:
                    if action in generic:
                        path, body = generic[action]
                        result = sdk.post(path, body=body, cast_to=object)
                    else:
                        result = call(sdk)
                    if not sync:
                        await result
                    raise AssertionError(action)
                except openai.APIStatusError as exc:
                    assert exc.status_code == fault
                    result = str(fault)
                except openai.APIConnectionError:
                    assert fault == 'lost'
                    result = 'disconnect'
                assert len(sent) == 1 and client.max_retries == 2 and transport.follow_redirects
                access = 'sdk_post' if action in generic else 'resource'
                results.append([action, access, fault, result, sent.copy()])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await run(True), async_=await run(False))))


asyncio.run(main())
