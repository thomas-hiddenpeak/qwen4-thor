"""Replay a single phase of a JSON to JSON or SSE operation without network access."""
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

AUTH = dict(key=b'q'*32, scope='fixture/project')
cases, tokens = CASES


async def run(sync):
    results = {}

    def send(req):
        assert not sent and req.url.host == 'q4t.invalid'
        assert req.method == ('POST' if route in ('key','cancel') else 'GET')
        path = '/v1/responses' + ('' if route == 'key' else '/'+rid)
        assert req.url.path == path + ('/cancel' if route == 'cancel' else '')
        if route == 'key':
            assert req.headers['Idempotency-Key'] == 'original'
            assert json.loads(req.content) == dict(body, q4t_replay_only=True)
        elif route == 'cancel':
            assert not req.content or json.loads(req.content) == {}
        else:
            assert not req.content
        if row['multi']:
            assert req.headers['OpenAI-Beta'] == 'responses_multi_agent=v1'
        sent.append([req.method, sorted(req.url.params.multi_items())])
        media = 'text/event-stream' if row['stream'] else 'application/json'
        return httpx.Response(200, content=row['saved'].encode(), headers={'content-type': media})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(send), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url='https://q4t.invalid/v1', api_key='fixture', http_client=transport, max_retries=0)
    try:
        for name,row in cases.items():
            sent = []
            body, route, rid = row['body'], row['route'], row['rid']
            issuing = 'status' in row
            opts = dict(beta=row['beta'], multi_agent=row['multi'])
            cursor = reader.ResponseStreamCursor(rid)
            if tokens:
                token = tokens[row['origin']]
                prior = reader.ResponsePending.from_checkpoint(token, response_id=rid, **AUTH)
                opts['pending'] = prior
            if route == 'key':
                operation = 'recover_stored_response'
                opts.update(key='original', capabilities=CAPS)
                if not issuing:
                    opts['response_id'] = rid
            elif route in ('get', 'cancel'):
                operation = 'retrieve_stored_response' if route == 'get' else 'cancel_background_response'
                opts['response_id'] = rid
            else:
                operation = 'replay_stored_response' if route == 'replay' else 'resume_stored_response'
                opts['cursor'] = cursor
            read = getattr(reader, operation + ('' if sync else '_async'))
            try:
                reply = read(client, body, **opts)
                if not sync:
                    reply = await reply
            except reader.ResponsePending as notice:
                assert issuing and notice.status == row['status'] and notice.response_id == rid, name
                state = notice.checkpoint(**AUTH) if hasattr(notice, 'checkpoint') else 'pending'
            except reader.ResponseStreamProtocolError as exc:
                assert not issuing and not row['valid'] and exc.response_id == rid, (name, str(exc))
                state = 'rejected'
            else:
                assert not issuing and reply.id == rid and reply.status == 'completed', name
                calls = reader.response_client_calls(reply, request=body)
                assert [c.call_id for c in calls] == row['calls'], name
                if row['answer'] is not None:
                    assert reply.output[-1].content[0].text.strip() == row['answer'], name
                elif not calls:
                    assert reader.response_structured_text(reply, request=body) == '{"revision": 792}', name
                state = 'calls' if calls else 'answer'
            if tokens:
                assert prior.checkpoint(**AUTH) == token
            results[name] = [sent, state, cursor.sequence_number, cursor.terminal]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(tag='python-' + openai.__version__, sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
