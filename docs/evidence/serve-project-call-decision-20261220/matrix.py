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
from tools.examples.test_response_project_receipt import RecordedResponses, lookup, without_tool


async def exercise(asynchronous, beta, kind, poll):
    rec = RecordedResponses()
    if poll:
        rec.structured()
    methods = []

    def handle(req):
        assert req.url.query == (b'beta=true' if beta else b'')
        assert req.headers['x-stainless-retry-count'] == '0'
        methods.append(req.method)
        if req.method == 'GET':
            assert req.url.path == '/v1/responses/' + rec.call['id']
            return httpx.Response(200, json=without_tool(rec.call, kind))
        assert req.method == 'POST' and req.url.path == '/v1/responses'
        body = json.loads(req.content)
        assert not body['stream'] and 'q4t_replay_only' not in body
        if poll:
            rec.pending = 'queued'
        data = rec.create(extra_body=body, extra_headers={'Idempotency-Key': req.headers['Idempotency-Key']},
                          stream=False)
        return httpx.Response(200, json=data if poll else without_tool(data, kind))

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
            job = lookup.ResponsesReleaseLookup(directory, api, beta=beta, structured=poll, **rec.options)
            if asynchronous:
                return await getattr(job, action+'_async')(capabilities=rec.caps)
            return getattr(job, action)(capabilities=rec.caps)

        reads = pool.enter_context(patch.object(lookup, '_read_revision', wraps=lookup._read_revision))
        if poll:
            try:
                await run('start')
                raise AssertionError('expected a pending response')
            except lookup.responses.ResponsePending as pending:
                assert pending.response_id == rec.call['id']
        outcomes = []
        for action in ('resume' if poll else 'start', 'resume'):
            try:
                await run(action)
                raise AssertionError('terminal was replaced')
            except lookup.ReleaseLookupError as exc:
                outcomes.append(exc.code)
        expected = 'lookup_refused' if kind == 'refusal' else 'lookup_no_call'
        assert outcomes == [expected] * 2 and not reads.called
        assert methods == (['POST', 'GET'] if poll else ['POST'])
        assert not (directory/'claim').exists() and not (directory/'final').exists()
        return dict(asynchronous=asynchronous, beta=beta, terminal=kind, poll=poll,
                    methods=methods, outcomes=outcomes, reads=reads.call_count)


async def main():
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        cases = [await exercise(mode, beta, kind, poll) for mode in (False, True)
                 for beta in (False, True) for kind in ('refusal', 'failed', 'incomplete', 'cancelled')
                 for poll in (False, True)]
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
