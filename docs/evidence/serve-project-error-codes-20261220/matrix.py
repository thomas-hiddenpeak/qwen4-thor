"""Read actual SDK errors using memory transports. No sockets or application secrets."""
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


async def exercise(asynchronous, beta, fault):
    rec = RecordedResponses()
    rec.structured()
    methods = []
    if fault == 'pending':
        rec.pending = 'queued'

    def handle(req):
        assert req.url.query == (b'beta=true' if beta else b'')
        assert req.headers['x-stainless-retry-count'] == '0'
        methods.append(req.method)
        if fault == 'http':
            return httpx.Response(409, json={'error': {'message': 'upstream conflict',
                                                       'code': 'lookup_refused'}})
        if req.method == 'GET':
            assert req.url.path == '/v1/responses/' + rec.answer['id']
            answer = rec.answer
            if fault == 'mismatch':
                answer['output'][0]['content'][0]['text'] = '{"publication_revision": 793}'
            else:
                answer['output'].insert(0, dict(id='msg_note', type='message', role='assistant',
                    status='completed', phase='commentary', content=[dict(type='refusal', refusal='private note')]))
                if fault == 'invalid':
                    answer['model'] = 'other'
            return httpx.Response(200, json=answer)
        assert req.method == 'POST' and req.url.path == '/v1/responses'
        body = json.loads(req.content)
        assert 'q4t_replay_only' not in body
        data = rec.create(extra_body=body, extra_headers={'Idempotency-Key': req.headers['Idempotency-Key']},
                          stream=body['stream'])
        if not body['stream']:
            return httpx.Response(200, json=data)
        if fault == 'remote':
            event = dict(type='error', sequence_number=0, code='lookup_refused', message='private note')
            raw = 'event: error\ndata: ' + json.dumps(event) + '\n\n'
            return httpx.Response(200, content=raw.encode(), headers={'Content-Type': 'text/event-stream'})
        with data as frames:
            raw = ''.join(f"event: {row['type']}\r\ndata: {json.dumps(row)}\r\n\r\n" for row in list(frames)[:2])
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
        api = client(api_key=rec.api_key, base_url=rec.base_url, http_client=http, max_retries=2)
        job = lookup.ResponsesReleaseLookup(directory, api, beta=beta, structured=True, **rec.options)
        reads = pool.enter_context(patch.object(lookup, '_read_revision', wraps=lookup._read_revision))
        outcomes = []
        short = fault in ('http', 'pending')
        for action in (['start'] if short or fault == 'remote' else ['start', 'resume']):
            try:
                if asynchronous:
                    await getattr(job, action+'_async')(capabilities=rec.caps)
                else:
                    getattr(job, action)(capabilities=rec.caps)
                raise AssertionError('unexpected release proof')
            except lookup.responses.ResponseStreamError as exc:
                assert exc.code == 'lookup_refused'
                outcomes.append(lookup.release_lookup_error_code(exc))
            except openai.APIStatusError as exc:
                assert exc.status_code == 409 and exc.code == 'lookup_refused'
                assert lookup.release_lookup_error_code(exc) is None
                outcomes.append('http')
            except lookup.responses.ResponsePending as exc:
                assert exc.response_id == rec.call['id'] and exc.status == 'queued'
                assert lookup.release_lookup_error_code(exc) is None
                outcomes.append('pending')
            except ValueError as exc:
                assert 'private note' not in str(exc)
                outcomes.append(lookup.release_lookup_error_code(exc))
        assert not (directory/'final').exists()
        if fault == 'remote':
            assert outcomes == ['lookup_remote'] and methods == ['POST', 'POST']
        else:
            assert outcomes == ([fault] if short else ['lookup_invalid', 'lookup_'+fault]), outcomes
            assert methods == (['POST'] if short else ['POST', 'POST', 'GET'])
        assert reads.call_count == int(not short)
        return dict(asynchronous=asynchronous, beta=beta, fault=fault,
                    methods=methods, outcomes=outcomes, reads=reads.call_count)


async def main():
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        cases = [await exercise(mode, beta, fault) for mode in (False, True) for beta in (False, True)
                 for fault in (sys.argv[1:] or ('http', 'pending', 'refused', 'mismatch', 'invalid', 'remote'))]
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
