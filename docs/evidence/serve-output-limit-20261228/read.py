"""Read the SDK stream and effective limits from an in-memory transport."""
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

    def send(req):
        assert not sent and req.url.host == 'q4t.invalid'
        assert req.method == ('POST' if route == 'key' else 'GET')
        assert req.url.path == '/v1/responses' + ('' if route == 'key' else '/'+rid)
        if route == 'key':
            assert req.headers['Idempotency-Key'] == 'original'
            assert json.loads(req.content) == dict(body, q4t_replay_only=True)
        else:
            assert not req.content
        sent.append([req.method, sorted(req.url.params.multi_items())])
        if row['multi']:
            assert req.headers['OpenAI-Beta'] == 'responses_multi_agent=v1'
        stream = row['stream']
        return httpx.Response(200, content=row['wire' if stream else 'saved'].encode(),
                              headers={'content-type': 'text/event-stream' if stream else 'application/json'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://q4t.invalid/v1', api_key='fixture', http_client=transport, max_retries=0)
    try:
        for name, row in CASES.items():
            sent = []
            body, route, rid = row['body'], row['route'], row['rid']
            cursor = reader.ResponseStreamCursor()
            auth = dict(scope='limits', key=b'q'*32)
            if row['prefix']:
                try:
                    reader.read_response_terminal(row['prefix'], request=body, cursor=cursor)
                except reader.ResponseStreamProtocolError as exc:
                    assert 'before a terminal' in str(exc) and cursor.sequence_number == 1, name
                else:
                    raise AssertionError(name)
                token = cursor.checkpoint(**auth)
                cursor = reader.ResponseStreamCursor.from_checkpoint(token, response_id=rid, **auth)
            opts = dict(beta=row['beta'], multi_agent=row['multi'])
            if route == 'key':
                operation = 'recover_stored_response'
                opts.update(key='original', capabilities=CAPS)
            elif route == 'get':
                operation = 'retrieve_stored_response'
                opts.update(response_id=rid, retrieval_include=row.get('get_include', []))
            else:
                operation = 'replay_stored_response' if route == 'replay' else 'resume_stored_response'
                opts.update(cursor=cursor, retrieval_include=row['include'])
            read = getattr(reader, operation + ('' if sync else '_async'))
            try:
                reply = read(client, body, **opts)
                if not sync:
                    reply = await reply
            except reader.ResponsePending as exc:
                assert exc.response_id == rid and exc.status == row['pending'], name
                state = exc.status
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid or route == 'key' and exc.response_id is None, name
                state = 'rejected'
            else:
                assert reply.id == rid and reply.status == 'completed', name
                calls = reader.response_client_calls(reply, request=body)
                assert [c.call_id for c in calls] == row['calls'], name
                if row['answer'] is not None:
                    assert reply.output[-1].content[0].text.strip() == row['answer']
                elif not calls:
                    assert reader.response_structured_text(reply, request=body) == '{"revision": 792}', name
                state = 'calls' if calls else 'answer'
            if row['prefix'] and (state == 'rejected' or route == 'replay'):
                assert cursor.checkpoint(**auth) == token, name
            results[name] = [sent, state, cursor.sequence_number, cursor.terminal]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
