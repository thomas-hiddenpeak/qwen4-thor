"""Record only errors raised while the Python SDK accumulates a native terminal."""
import asyncio
import json
from pathlib import Path
import runpy
import sys
import traceback

HERE = Path(__file__).resolve().parent
driver = runpy.run_path(str(HERE.parent / 'serve-assistant-stream-binding-20261214/replay.py'))
openai, httpx = driver['openai'], driver['httpx']


def failure(exc):
    frame = traceback.extract_tb(exc.__traceback__)[-1]
    assert frame.filename.endswith('/openai/lib/streaming/_assistants.py')
    assert frame.line == 'content = event.data.content[self._current_message_content_index]'
    assert str(exc) == 'list index out of range'
    return dict(error=type(exc).__name__, method=frame.name, statement=frame.line)


async def capture(row):
    requests = []

    def reply(request):
        assert request.method == 'POST' and request.url.path == row['path']
        assert json.loads(request.content) == row['request']
        requests.append(request.url.path)
        return httpx.Response(200, content=row['sse'].encode(),
                              headers={'content-type': 'text/event-stream'})

    options = dict(api_key='fixture', base_url='https://replay.invalid/v1', max_retries=0)
    with httpx.Client(transport=httpx.MockTransport(reply), trust_env=False) as http:
        with openai.OpenAI(http_client=http, **options) as client:
            try:
                driver['consume'](driver['manager'](client, row), **row['options'])
            except IndexError as exc:
                sync = failure(exc)
            else:
                raise AssertionError('Expected SDK accumulator failure')
    async with httpx.AsyncClient(transport=httpx.MockTransport(reply), trust_env=False) as http:
        async with openai.AsyncOpenAI(http_client=http, **options) as client:
            async with driver['manager'](client, row) as stream:
                try:
                    await driver['read_assistant_messages_async'](stream, **row['options'])
                except IndexError as exc:
                    asynchronous = failure(exc)
                else:
                    raise AssertionError('Expected async SDK accumulator failure')
    assert len(requests) == 2
    return dict(sync=sync, asynchronous=asynchronous, requests=2)


if __name__ == '__main__':
    print(json.dumps({k: asyncio.run(capture(v)) for k, v in json.load(sys.stdin).items()}))
