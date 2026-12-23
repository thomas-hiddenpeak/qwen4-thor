"""Exercise both official Python iterator entry points on the supplied loopback capture."""
import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import openai

if openai.__version__.split('.')[0] == '2':
    from httpx import RemoteProtocolError
else:
    from httpx2 import RemoteProtocolError


def position(cursor):
    return dict(response_id=cursor.response_id, sequence_number=cursor.sequence_number)


def failure(error, reader):
    return dict(kind='event_error' if isinstance(error, reader.ResponseStreamError) else 'sdk_error',
                message=str(error), code=error.code, param=getattr(error, 'param', None),
                response_id=getattr(error, 'response_id', None),
                sequence_number=getattr(error, 'sequence_number', None))


def sync_cases(client, names, aggregate, reader, recovery):
    results = {}
    for name in names:
        params = dict(model='thor-replay', input=name)
        cursor = reader.ResponseStreamCursor() if recovery else None
        options = {'cursor': cursor} if recovery else {}
        try:
            manager = (client.responses.stream(**params) if aggregate
                       else client.responses.create(stream=True, **params))
            with manager as events:
                result = reader.read_response_terminal(events, **options)
            results[name] = dict(kind='resource', resource=result.model_dump(mode='json'))
        except (RemoteProtocolError, openai.APIConnectionError) as error:
            if not recovery or name != 'interrupted':
                raise
            saved = position(cursor)
            with client.responses.retrieve(cursor.response_id, stream=True,
                                           starting_after=cursor.sequence_number) as rest:
                result = reader.read_response_terminal(rest, cursor=cursor)
            results[name] = dict(kind='resumed', error=type(error).__name__, checkpoint=saved,
                                 final=position(cursor), resource=result.model_dump(mode='json'))
        except (reader.ResponseStreamError, openai.APIError) as error:
            results[name] = failure(error, reader)
            if recovery:
                results[name]['checkpoint'] = position(cursor)
    return results


async def async_cases(client, names, aggregate, reader, recovery):
    results = {}
    for name in names:
        params = dict(model='thor-replay', input=name)
        cursor = reader.ResponseStreamCursor() if recovery else None
        options = {'cursor': cursor} if recovery else {}
        try:
            manager = (client.responses.stream(**params) if aggregate
                       else await client.responses.create(stream=True, **params))
            async with manager as events:
                result = await reader.read_response_terminal_async(events, **options)
            results[name] = dict(kind='resource', resource=result.model_dump(mode='json'))
        except (RemoteProtocolError, openai.APIConnectionError) as error:
            if not recovery or name != 'interrupted':
                raise
            saved = position(cursor)
            async with await client.responses.retrieve(cursor.response_id, stream=True,
                                                       starting_after=cursor.sequence_number) as rest:
                result = await reader.read_response_terminal_async(rest, cursor=cursor)
            results[name] = dict(kind='resumed', error=type(error).__name__, checkpoint=saved,
                                 final=position(cursor), resource=result.model_dump(mode='json'))
        except (reader.ResponseStreamError, openai.APIError) as error:
            results[name] = failure(error, reader)
            if recovery:
                results[name]['checkpoint'] = position(cursor)
    return results


async def main():
    request = json.load(sys.stdin)
    path = Path(request['reader']).resolve(strict=True)
    spec = importlib.util.spec_from_file_location('q4t_responses_stream', path)
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    options = dict(api_key='local-replay', base_url=request['base'], max_retries=0, timeout=10)
    recovery = request.get('recovery', False)
    modes = {}
    with openai.OpenAI(**options) as client:
        for mode, aggregate in [('sync_create', False), ('sync_stream', True)]:
            modes[mode] = sync_cases(client, request['cases'], aggregate, reader, recovery)
    async with openai.AsyncOpenAI(**options) as client:
        for mode, aggregate in [('async_create', False), ('async_stream', True)]:
            modes[mode] = await async_cases(client, request['cases'], aggregate, reader, recovery)
    print(json.dumps(dict(sdk='python-' + openai.__version__, modes=modes,
                          reader_sha256=hashlib.sha256(Path(reader.__file__).read_bytes()).hexdigest())))


if __name__ == '__main__':
    asyncio.run(main())
