"""Replay one SDK's original Run streams, using public Python sync and async APIs."""
import asyncio
import importlib
import json
from pathlib import Path
import sys
from unittest import TestCase

import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_audit.assistant_stream_reader import consume
from tools.serve_responses.stream_client import read_assistant_messages_async

httpx = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])


def manager(client, row):
    args = {k: v for k, v in row['request'].items() if k != 'stream'}
    threads, run = client.beta.threads, row['run']
    if row['operation'] == 'create':
        return threads.create_and_run_stream(**args)
    if row['operation'] == 'submit':
        return threads.runs.submit_tool_outputs_stream(
            run_id=run['id'], thread_id=run['thread_id'], **args)
    return threads.runs.stream(thread_id=run['thread_id'], **args)


async def replay(rows):
    cases = {}
    for name, row in rows.items():
        requests = []

        def reply(request):
            assert request.method == 'POST' and request.url.path == row['path']
            assert json.loads(request.content) == row['request']
            requests.append(request.url.path)
            return httpx.Response(200, content=row['sse'].encode(),
                                  headers={'content-type': 'text/event-stream'})

        options = dict(api_key='fixture', base_url='https://replay.invalid/v1', max_retries=0)
        missing = row.get('missing_terminal', False)
        reject = row.get('reject', False)
        pattern = 'before the final Assistant message' if missing else 'Assistant'
        with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http:
            with openai.OpenAI(http_client=http, **options) as client:
                if missing or reject:
                    with TestCase().assertRaisesRegex(ValueError, pattern):
                        consume(manager(client, row), **row['options'])
                else:
                    result = consume(manager(client, row), **row['options'])
                    assert result['messages'] == row['messages'] and result['run'] == row['run'], name
                    assert result['steps'] == row['steps'], name
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False) as http:
            async with openai.AsyncOpenAI(http_client=http, **options) as client:
                async with manager(client, row) as stream:
                    if missing or reject:
                        with TestCase().assertRaisesRegex(ValueError, pattern):
                            await read_assistant_messages_async(stream, **row['options'])
                    else:
                        messages = await read_assistant_messages_async(stream, **row['options'])
                        run = await stream.get_final_run()
                        assert [m.model_dump(exclude_unset=True) for m in messages] == row['messages'], name
                        assert run.model_dump(exclude_unset=True) == row['run'], name
        assert len(requests) == 2, name
        cases[name] = dict(messages='rejected' if reject else 'missing_terminal' if missing else len(row['messages']),
                           status=row['run']['status'], requests=len(requests))
    return cases


if __name__ == '__main__':
    print(json.dumps(dict(version=openai.__version__, cases=asyncio.run(replay(json.load(sys.stdin))))))
