"""Exercise both official Python iterator entry points on the supplied loopback capture."""
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import openai

def failure(error, reader):
    return dict(kind='event_error' if isinstance(error, reader.ResponseStreamError) else 'sdk_error',
                message=str(error), code=error.code, param=getattr(error, 'param', None),
                response_id=getattr(error, 'response_id', None),
                sequence_number=getattr(error, 'sequence_number', None))


def sync_cases(client, names, aggregate, reader):
    results = {}
    for name in names:
        params = dict(model='thor-replay', input=name)
        try:
            manager = (client.responses.stream(**params) if aggregate
                       else client.responses.create(stream=True, **params))
            with manager as events:
                result = reader.read_response_terminal(events)
            results[name] = dict(kind='resource', resource=result.model_dump(mode='json'))
        except (reader.ResponseStreamError, openai.APIError) as error:
            results[name] = failure(error, reader)
    return results


async def async_cases(client, names, aggregate, reader):
    results = {}
    for name in names:
        params = dict(model='thor-replay', input=name)
        try:
            manager = (client.responses.stream(**params) if aggregate
                       else await client.responses.create(stream=True, **params))
            async with manager as events:
                result = await reader.read_response_terminal_async(events)
            results[name] = dict(kind='resource', resource=result.model_dump(mode='json'))
        except (reader.ResponseStreamError, openai.APIError) as error:
            results[name] = failure(error, reader)
    return results


async def main():
    request = json.load(sys.stdin)
    path = Path(request['reader']).resolve(strict=True)
    spec = importlib.util.spec_from_file_location('q4t_responses_stream', path)
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    options = dict(api_key='local-replay', base_url=request['base'], max_retries=0, timeout=10)
    modes = {}
    with openai.OpenAI(**options) as client:
        for mode, aggregate in [('sync_create', False), ('sync_stream', True)]:
            modes[mode] = sync_cases(client, request['cases'], aggregate, reader)
    async with openai.AsyncOpenAI(**options) as client:
        for mode, aggregate in [('async_create', False), ('async_stream', True)]:
            modes[mode] = await async_cases(client, request['cases'], aggregate, reader)
    print(json.dumps(dict(sdk='python-' + openai.__version__, modes=modes,
                          reader_sha256=hashlib.sha256(Path(reader.__file__).read_bytes()).hexdigest())))


if __name__ == '__main__':
    asyncio.run(main())
