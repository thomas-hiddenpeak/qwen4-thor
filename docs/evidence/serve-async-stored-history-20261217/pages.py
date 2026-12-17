"""Replay an actual mixed refusal/tool history with AsyncOpenAI and no network."""
import asyncio
import gzip
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

ROOT = next(p for p in Path(__file__).resolve().parents if (p / '.git').exists())
sys.path.append(sys.argv[1])
sys.path.insert(0, str(ROOT))
from tools.ci.selected_unit import schema_versions_match
from tools.examples import chat_client
from tools.serve_chat_storage.python_client import (
    list_stored_messages_async, restore_stored_history_async, stored_messages_validator)

assert schema_versions_match()
wire = json.loads(gzip.decompress((ROOT/'docs/evidence/serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
path = wire[3]['path'].split('?')[0]
completion = path.split('/')[4]
rows = [row for r in wire[3:5] for row in json.loads(r['body'])['data']]
assert len(rows) == 6
validator = stored_messages_validator()


def page(items, more=False):
    return dict(object='list', data=items, first_id=items[0]['id'] if items else None,
                last_id=items[-1]['id'] if items else None, has_more=more)


pages = [page(rows[:2], True), page(rows[2:4], True), page(rows[4:])]
reference = chat_client.restore_stored_messages(completion, pages, expected_count=6)
assert reference[1]['content'][1]['refusal'] == 'No '
assert reference[4]['tool_call_id'] == reference[3]['tool_calls'][0]['id']
assert json.loads(reference[4]['content']) == {'revision': 762}


def body(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


class Stream(httpx.AsyncByteStream):
    def __init__(self, data, waiting=None):
        self.data, self.waiting = data, waiting
        self.closed = 0

    async def __aiter__(self):
        yield self.data[:19]
        if self.waiting is not None:
            self.waiting.set()
            await asyncio.Event().wait()
        yield self.data[19:]

    async def aclose(self):
        self.closed += 1


async def run():
    cases = {}
    normal = [(p, dict(order='asc', limit='2', **({'after': pages[i-1]['last_id']} if i else {})))
              for i, p in enumerate(pages)]
    calls = []
    waiting = asyncio.Event()

    async def dispatch(request):
        assert request.method == 'GET' and request.url.host == 'q4t.invalid'
        assert request.url.path == path
        i = len(calls)
        data, params = plan[i]
        assert dict(request.url.params) == params
        status = 200
        if label == 'partial':
            status = 206
        if label == 'missing':
            status, data = 404, dict(error=dict(message='missing', type='not_found'))
        if label == 'busy':
            status, data = 503, dict(error=dict(message='busy', type='overloaded'))
        encoded = body(data)
        if label == 'duplicate':
            encoded = b'{"has_more":true,' + encoded[1:]
        stream = Stream(encoded, waiting if label == 'cancel' and i == 1 else None)
        calls.append(stream)
        return httpx.Response(status, headers={'content-type': 'application/json'}, stream=stream)

    async with openai.AsyncOpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(dispatch))) as client:
        async def read():
            return await restore_stored_history_async(client, completion, validator=validator,
                                                       expected_count=6, page_size=2)

        async def single(**options):
            return await list_stored_messages_async(client, completion, validator=validator,
                                                     expected_count=6, **options)

        for label, size, outcome in (
                ('reverse', 1, 'page'), ('exhausted', 1, 'page'),
                ('truncated', 1, 'remaining count'), ('cursor', 1, 'page cursors'),
                ('wrong-tool', 3, 'unexpected stored tool result'), ('duplicate', 1, 'duplicate JSON key'),
                ('partial', 1, 'complete stored message JSON page'), ('missing', 1, '404'),
                ('busy', 1, '503'), ('bytes', 2, 'history exceeds byte limit'),
                ('cancel', 2, 'cancelled'), ('restore', 3, 'history')):
            calls.clear()
            plan = normal.copy()
            if label == 'truncated':
                plan[0] = (dict(pages[0], has_more=False), normal[0][1])
            if label == 'cursor':
                plan[0] = (dict(pages[0], first_id=None), normal[0][1])
            if label == 'wrong-tool':
                plan[-1] = (page([dict(rows[4], tool_call_id='other'), rows[5]]), normal[2][1])
            try:
                if label == 'reverse':
                    plan = [(page(rows[5:3:-1], True), dict(order='desc', limit='2'))]
                    assert await single(order='desc', limit=2) == plan[0][0]
                    result = 'page'
                elif label == 'exhausted':
                    plan = [(page([]), dict(after=rows[-1]['id']))]
                    assert await single(after=rows[-1]['id']) == plan[0][0]
                    result = 'page'
                elif label == 'cancel':
                    task = asyncio.create_task(read())
                    await asyncio.wait_for(waiting.wait(), timeout=3)
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        assert task.cancelled()
                        result = 'cancelled'
                    else:
                        raise AssertionError('cancellation swallowed')
                else:
                    limit = (len(body(pages[0])) + len(body(pages[1])) - 1
                             if label == 'bytes' else chat_client.MAX_RESPONSE_BYTES)
                    with patch.object(chat_client, 'MAX_RESPONSE_BYTES', limit):
                        history = await read()
                    assert history == reference
                    result = 'history'
            except openai.APIStatusError as error:
                result = str(error.status_code)
            except ValueError as error:
                assert outcome in str(error), (label, error)
                result = outcome
            assert result == outcome and len(calls) == size, (label, result, len(calls))
            assert all(s.closed == 1 for s in calls), (label, [s.closed for s in calls])
            cases[label] = dict(gets=len(calls), closed=sum(s.closed for s in calls), result=result)
    print(json.dumps(dict(version=openai.__version__, cases=cases,
                          history_sha256=hashlib.sha256(body(reference)).hexdigest())))


asyncio.run(run())
