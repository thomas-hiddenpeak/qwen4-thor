"""Validate local receipts across pinned SDKs without opening network connections."""
import asyncio
from contextlib import AsyncExitStack
import json
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup


async def exercise(asynchronous, beta, structured):
    rec = RecordedResponses()
    if structured:
        rec.structured()
    methods = []

    def handle(req):
        assert req.url.query == (b'beta=true' if beta else b'')
        assert req.headers['x-stainless-retry-count'] == '0'
        methods.append(req.method)
        if req.method == 'GET':
            assert req.url.path == '/v1/responses/' + rec.answer['id']
            return httpx.Response(200, json=rec.answer)
        assert req.method == 'POST' and req.url.path == '/v1/responses'
        body = json.loads(req.content)
        assert 'q4t_replay_only' not in body
        data = rec.create(extra_body=body, extra_headers={'Idempotency-Key': req.headers['Idempotency-Key']},
                          stream=body['stream'])
        if not body['stream']:
            return httpx.Response(200, json=data)
        with data as frames:
            raw = ''.join(f"event: {row['type']}\r\ndata: {json.dumps(row)}\r\n\r\n" for row in list(frames)[:5])
        return httpx.Response(200, content=raw.encode(), headers={'Content-Type': 'text/event-stream'})

    async with AsyncExitStack() as pool:
        parent = pool.enter_context(tempfile.TemporaryDirectory(dir='.q4t-work'))
        directory = Path(parent)/'operation'
        config = dict(transport=httpx.MockTransport(handle), trust_env=False)
        if asynchronous:
            http = await pool.enter_async_context(httpx.AsyncClient(**config))
            client = openai.AsyncOpenAI
        else:
            http = pool.enter_context(httpx.Client(**config))
            client = openai.OpenAI
        api = client(api_key=rec.api_key, base_url=rec.base_url, http_client=http)

        async def run(action='resume'):
            job = lookup.ResponsesReleaseLookup(directory, api, beta=beta, structured=structured, **rec.options)
            if asynchronous:
                return await getattr(job, action+'_async')(capabilities=rec.caps)
            return getattr(job, action)(capabilities=rec.caps)

        reads = pool.enter_context(patch.object(lookup, '_read_revision', wraps=lookup._read_revision))
        try:
            await run('start')
            raise AssertionError('incomplete stream accepted')
        except lookup.responses.ResponseStreamProtocolError:
            pass
        assert methods == ['POST', 'POST'] and reads.call_count == 1
        path = directory/'answer-events'
        raw = path.read_bytes()
        offsets = []
        pos = 32
        while pos < len(raw):
            offsets.append(pos)
            pos += 36 + int.from_bytes(raw[pos:pos + 4], 'big')
        assert len(offsets) == 5 and pos == len(raw)
        for complete in (False, True):
            before = list(methods)
            for end in offsets:
                path.write_bytes(raw[:end])
                try:
                    await run()
                    raise AssertionError('truncated prefix accepted')
                except lookup.UnresolvedRead as exc:
                    assert lookup.release_lookup_error_code(exc) == 'lookup_unresolved'
                assert reads.call_count == 1 and methods == before
                assert (directory/'final').exists() == complete
            path.write_bytes(raw)
            result = await run()
            assert result['publication_revision'] == 792
            if complete:
                assert result == first
            else:
                first = result
        assert methods == ['POST', 'POST', 'GET'] and reads.call_count == 1
        return dict(asynchronous=asynchronous, beta=beta, structured=structured, requests=methods,
                    cuts=offsets, refused=2 * len(offsets), reads=reads.call_count,
                    reopened=result['publication_revision'])


async def main():
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        cases = [await exercise(mode, beta, structured) for mode in (False, True)
                 for beta in (False, True) for structured in (False, True)]
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
