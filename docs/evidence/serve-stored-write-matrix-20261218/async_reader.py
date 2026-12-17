"""Replay missing AsyncOpenAI header paths and stale first reads on both SDK modes."""
import asyncio
import inspect
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path[:0] = [sys.argv[1], str(Path(__file__).resolve().parents[3])]
sys.path.append(sys.argv[2])
from tools.serve_chat_storage.python_client import (
    chat, restore_stored_turn, restore_stored_turn_async, stored_messages_validator)

assert Path(chat.__file__).is_relative_to(Path(sys.argv[1]))
data = json.load(sys.stdin)
records, wire = data['requests'], data['wire']
validator = stored_messages_validator()
calls, queue = [], []


def request(name):
    return dict(json.loads(wire[name+'.request']), cancel_token='a'*64)


def send(req):
    name = queue.pop(0)
    row = records[name]
    url = urlsplit(str(req.url))
    assert url.netloc == 'q4t.invalid' and req.method == row['method']
    assert url.path == row['path'].split('?')[0]
    assert req.headers['x-stainless-retry-count'] == '0'
    if req.method == 'POST':
        assert json.loads(req.content) == request(name)
        assert req.headers.get('idempotency-key') == ('k-'+row['keyed'] if row['keyed'] else None)
    else:
        assert parse_qs(url.query)['q4t_history_id'] == parse_qs(urlsplit(row['path']).query)['q4t_history_id']
    headers = {'content-type':row['media']}
    if row['history']:
        headers['x-q4t-chat-history'] = row['history'][0]
    if row['retry']:
        headers['x-should-retry'] = row['retry'][0]
    calls.append([name, row['status'], req.headers['x-stainless-retry-count']])
    return httpx.Response(row['status'], content=wire[name+'.wire'].encode(), headers=headers)


async def main():
    body = request('create-a')
    args = (body['request_id'], body)
    opts = dict(validator=validator, expected_history_id=records['create-a']['history'][0])
    cfg = dict(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2)
    queue.append('stale-first-detail')
    with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send)), **cfg) as client:
        try:
            restore_stored_turn(client, *args, **opts)
            raise AssertionError('delivered replacement')
        except openai.APIStatusError as exc:
            assert exc.status_code == 409 and exc.code == 'stored_chat_history_changed'
    assert not queue and len(calls)==1
    saved = {'sync':calls.copy()}
    calls.clear()
    queue.append('stale-first-detail')
    async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=httpx.MockTransport(send)), **cfg) as client:
        try:
            await restore_stored_turn_async(client, *args, **opts)
            raise AssertionError('delivered replacement')
        except openai.APIStatusError as exc:
            assert exc.status_code == 409 and exc.code == 'stored_chat_history_changed'
        assert not queue and len(calls)==1
        history = {}
        for name in ['create-a','lookup-a','create-b','create-c','lookup-c','create-d']:
            suffix = name[-1]
            body = request('create-'+suffix)
            options = dict(body)
            extra = {k:options.pop(k) for k in ('request_id','cancel_token','chat_template_kwargs')}
            if name.startswith('lookup'):
                extra['q4t_replay_only'] = True
            key = records[name]['keyed']
            queue.append(name)
            raw = await client.with_options(max_retries=0).chat.completions.with_raw_response.create(
                **options, extra_body=extra, extra_headers={'Idempotency-Key':'k-'+key} if key else {})
            tag = raw.headers['x-q4t-chat-history']
            assert tag == records[name]['history'][0]
            if name.startswith('lookup'):
                assert tag == history['create-'+suffix]
            history[name] = tag
            reply = raw.parse()
            if inspect.isawaitable(reply):
                reply = await reply
            if body['stream']:
                events = [event async for event in reply]
                assert events[-1].usage.completion_tokens > 0
                assert [c.index for ev in events for c in ev.choices if c.finish_reason=='stop']==list(range(body.get('n',1)))
            else:
                assert reply.id==body['request_id'] and reply.choices[0].message.content.strip()=='42'
            if name in ('create-b','create-c'):
                queue.extend(['detail-'+suffix,'messages-'+suffix])
                turn = await restore_stored_turn_async(client,body['request_id'],body,
                                                       validator=validator,expected_history_id=tag)
                assert turn['history_id']==tag and turn['messages']==body['messages']
            assert not queue
        saved.update(history=history,**{'async':calls})
    print(json.dumps({'python-'+openai.__version__:saved}))


asyncio.run(main())
