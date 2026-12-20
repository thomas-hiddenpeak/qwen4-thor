"""Replay compact and inspect the subsequent named Responses request without a network."""
import asyncio
import hashlib
import importlib
import json
from pathlib import Path
import runpy
import sys

import openai
import pydantic

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from compact_client import CompactWindow
sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'tools/serve_responses'))
from write_client import single_write_client

tag = 'python-'+openai.__version__
cases = list(runpy.run_path(str(Path(__file__).with_name('cases.py')))['cases'](tag))


def digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


async def exercise(sync, example=False):
    sent, results = [], {}

    def dispatch(request):
        assert request.url.host == 'q4t.invalid' and request.method == 'POST'
        body = json.loads(request.content)
        target = request.url.raw_path.decode()
        sent.append([target, digest(body)])
        if len(sent) == 1:
            assert target == '/v1/responses/compact'+suffix
            assert digest(body) == digest(row['request'])
            return http.Response(200, json=row['window'])
        assert len(sent) == 2 and target == '/v1/responses'
        # The terminal marker only records a serialization attempt. It is
        # deliberately not a continuation answer or a server acceptance.
        return http.Response(400, json={'error':{'message':'captured'}})

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(dispatch), trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', http_client=transport, max_retries=0,
        _strict_response_validation=not example)
    try:
        for row in cases:
            sent.clear()
            suffix = '?'+row['query'] if row['query'] else ''
            try:
                view = single_write_client(sdk) if example else sdk
                task = view.post('/responses/compact'+suffix, cast_to=object if example else CompactWindow,
                                 body=row['request'])
                window = task if sync else await task
                if example:
                    window = CompactWindow.model_validate(window, strict=True)
            except (openai.APIResponseValidationError, pydantic.ValidationError):
                results[row['key']] = ['reject', sent.copy()]
                continue
            assert isinstance(window, CompactWindow)
            actual = window.to_dict()
            if digest(actual) != digest(row['window']):
                results[row['key']] = ['altered', sent.copy()]
                continue
            try:
                view = single_write_client(sdk) if example else sdk
                task = view.responses.create(model=row['request']['model'], input=actual['output'], store=False)
                if not sync:
                    await task
                raise AssertionError('Missing transport marker')
            except openai.BadRequestError as exc:
                assert exc.body['message'] == 'captured'
            results[row['key']] = ['sent', sent.copy()]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


sync = asyncio.run(exercise(True))
async_ = asyncio.run(exercise(False))
assert sync == asyncio.run(exercise(True, example=True))
assert async_ == asyncio.run(exercise(False, example=True))
print(json.dumps(dict(version=openai.__version__, sync=sync, async_=async_)))
