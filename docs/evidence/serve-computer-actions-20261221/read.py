"""Read the SDK stream and optional same-ID diagnostic from an in-memory transport."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/serve_responses'))
import stream_client as reader

CASES = json.load(sys.stdin)
CAPS = dict(responses=dict(creation_receipt=dict(
    header='Idempotency-Key', requires_store=True, lookup_field='q4t_replay_only',
    lookup_value=True, recovery='retrieve_original_resource_or_stream',
    missing_receipt='stored_write_outcome_unknown')))


async def run(sync):
    results = {}

    def get(req):
        assert req.url.host == 'q4t.invalid'
        keyed = mode.startswith('key-')
        assert req.method == ('POST' if keyed else 'GET')
        assert req.url.path == '/v1/responses' + ('' if keyed else '/'+rid)
        if keyed:
            assert req.headers['Idempotency-Key'] == 'original'
            assert json.loads(req.content) == dict(body, q4t_replay_only=True), name
        stream = not reads and mode not in ('get', 'key-json')
        query = dict(stream='true') if stream and not keyed else {}
        if beta:
            query['beta'] = 'true'
        if stream and after is not None:
            query.update(starting_after=str(after))
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        assert len(reads) == (1 if not stream and mode == 'lookup' else 0)
        reads.append(stream)
        return httpx.Response(200, content=row['wire' if stream else 'saved'].encode(),
                              headers={'content-type': 'text/event-stream' if stream else 'application/json'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(get), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://q4t.invalid/v1', api_key='fixture', http_client=transport, max_retries=0)
    try:
        for name, row in CASES.items():
            rid, after = row['rid'], row['after']
            cursor = reader.ResponseStreamCursor(rid, after)
            body, mode, beta = row['body'], row['mode'], row['beta']
            extra = {'beta':'true'} if beta else {}
            options = dict(cursor=cursor, request=body, retrieve_stored=lambda response_id:
                           client.responses.retrieve(response_id, extra_query=extra))
            reads = []
            try:
                if mode.startswith('key-'):
                    params = dict(beta=beta, key='original', capabilities=CAPS)
                    value = (reader.recover_stored_response(client, body, **params) if sync else
                             await reader.recover_stored_response_async(client, body, **params))
                elif mode == 'lookup':
                    stream = client.responses.retrieve(rid, stream=True, extra_query=extra)
                    if sync:
                        with stream:
                            value = reader.read_response_terminal(stream, **options)
                    else:
                        async with await stream as events:
                            value = await reader.read_response_terminal_async(events, **options)
                elif mode == 'get':
                    value = (reader.retrieve_stored_response(client, body, response_id=rid, beta=beta) if sync else
                             await reader.retrieve_stored_response_async(client, body, response_id=rid, beta=beta))
                else:
                    value = (reader.resume_stored_response(client, body, cursor=cursor, beta=beta) if sync else
                             await reader.resume_stored_response_async(client, body, cursor=cursor, beta=beta))
            except reader.ResponseStreamProtocolError as exc:
                if exc.response_id is None:
                    # Only a keyed read with no confirmed ID can reject the
                    # raw tool echo before the SDK returns a typed response.
                    assert mode.startswith('key-') and name.startswith('echo-'), name
                    state = 'rejected-before-id'
                else:
                    assert exc.response_id == rid
                    state = 'rejected'
            else:
                assert value.id == rid
                state = value.status
                calls = reader.response_client_calls(value, request=body)
                if '/native/' in name:
                    assert len(calls) == 1 and calls[0].call_id == row['calls'][0]
                    state = 'plain'
                    text = None
                else:
                    text = reader.response_structured_text(value, request=body)
                if text is not None:
                    assert text == '{"revision": 792}', name
                    state = 'answer'
                if calls and state != 'plain':
                    assert [x.call_id for x in calls] == row['calls']
                    state = 'both' if text is not None else 'tool'
            results[name] = [reads, state, cursor.terminal, cursor.sequence_number]
            if 'repair' in row and state == 'rejected':
                after, reads = 1, []
                row = dict(row, wire=row['repair'])
                retried = (reader.resume_stored_response(client, body, cursor=cursor, beta=beta)
                           if sync else await reader.resume_stored_response_async(
                               client, body, cursor=cursor, beta=beta))
                calls = reader.response_client_calls(retried, request=body)
                assert [x.call_id for x in calls] == row['calls']
                assert reader.response_structured_text(retried, request=body) is None
                results[name].append([reads, cursor.terminal, cursor.sequence_number])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
