"""Run the installed official Python SDK against the supplied loopback responses."""
import asyncio
import importlib.util
import json
from pathlib import Path
import sys

import openai


def observed(cursor, calls, result=None, error=None):
    return dict(id=cursor.response_id, sequence=cursor.sequence_number, lookup_ids=calls,
                resource=result.model_dump(mode='json', by_alias=True) if result is not None else None, error=error)


def setup(name, case):
    cursor = reader.ResponseStreamCursor(case['id'], case['after'])
    query = {'include_obfuscation': False}
    if case['after'] is not None:
        query['starting_after'] = case['after']
    headers = {'X-Test-Case': name}
    return cursor, query, headers


def sync_cases(client, plan):
    results = {}
    for name, case in plan['cases'].items():
        cursor, query, headers = setup(name, case)
        calls = []

        def lookup(identifier):
            calls.append(identifier)
            return client.responses.retrieve(identifier, extra_headers=headers)

        try:
            with client.responses.retrieve(cursor.response_id, stream=True, extra_headers=headers, **query) as stream:
                final = reader.read_response_terminal(stream, cursor=cursor, retrieve_stored=lookup)
        except openai.NotFoundError as exc:
            assert name == 'lookup_404' and exc.status_code == 404
            results[name] = observed(cursor, calls, error=type(exc).__name__)
        else:
            results[name] = observed(cursor, calls, final)
    return results


async def async_cases(client, plan):
    results = {}
    for name, case in plan['cases'].items():
        cursor, query, headers = setup(name, case)
        calls = []

        async def lookup(identifier):
            calls.append(identifier)
            return await client.responses.retrieve(identifier, extra_headers=headers)

        try:
            stream = await client.responses.retrieve(cursor.response_id, stream=True, extra_headers=headers, **query)
            async with stream:
                final = await reader.read_response_terminal_async(stream, cursor=cursor, retrieve_stored=lookup)
        except openai.NotFoundError as exc:
            assert name == 'lookup_404' and exc.status_code == 404
            results[name] = observed(cursor, calls, error=type(exc).__name__)
        else:
            results[name] = observed(cursor, calls, final)
    return results


if __name__ == '__main__':
    plan = json.load(sys.stdin)
    spec = importlib.util.spec_from_file_location('stored_terminal_reader', Path(plan['reader']))
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    modes = {}
    for strict in (False, True):
        for style in ('sync', 'async'):
            mode = style + ('_strict' if strict else '')
            options = dict(base_url=plan['base'], api_key='loopback', timeout=12, max_retries=0,
                           _strict_response_validation=strict, default_headers={'X-Test-Mode': mode})
            if style == 'sync':
                with openai.OpenAI(**options) as client:
                    modes[mode] = sync_cases(client, plan)
            else:
                async def run():
                    async with openai.AsyncOpenAI(**options) as client:
                        return await async_cases(client, plan)
                modes[mode] = asyncio.run(run())
    print(json.dumps(dict(version=openai.__version__, modes=modes)))
