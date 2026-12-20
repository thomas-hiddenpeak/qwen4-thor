"""Use a standalone reader and, optionally, the real synchronous and asynchronous SDK helpers."""
import asyncio
from copy import deepcopy
from email.message import Message
import io
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

root = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root), str(Path.cwd())]
from tools.examples import chat_client as chat
assert Path(chat.__file__).resolve().is_relative_to(root)
if len(sys.argv) == 3:
    import openai
    if openai.__version__.startswith('2.'):
        import httpx
    else:
        import httpx2 as httpx
    sys.path.append(sys.argv[2])
    from tools.serve_chat_storage import python_client as sdk
    assert sdk.chat is chat
    assert Path(sdk.__file__).resolve().is_relative_to(root)
    validator = sdk.stored_messages_validator(Path.cwd()/'docs/serve-application-v1.schema.json')


async def read(mode, row):
    request = deepcopy(row['request'])
    cid, tag = row['id'], row['tag']
    options = dict(page_size=row['size'], expected_history_id=row.get('expected'))
    gets = []

    def payload(method, url):
        u = urlsplit(url)
        i = len(gets)
        assert method == 'GET' and u.netloc == 'q4t.invalid' and i < len(row['wire'])
        assert u.path == '/v1/chat/completions/' + cid + ('/messages' if i else '')
        check = tag if i else row.get('expected')
        assert parse_qs(u.query).get('q4t_history_id') == ([check] if check else None)
        if i:
            query = parse_qs(u.query)
            assert query['limit'] == [str(row['size'])] and query['order'] == ['asc']
            assert query.get('after') == ([json.loads(row['wire'][i-1])['last_id']] if i>1 else None)
        if i == row.get('switch'):
            headers['x-q4t-chat-history'] = 'b'*32
        gets.append(u.path)
        return row['wire'][i].encode()

    headers = {'content-type': 'application/json', 'x-q4t-chat-history': tag}

    def open_response(req, timeout):
        result = io.BytesIO(payload(req.get_method(), req.full_url))
        result.status, result.headers = 200, Message()
        for key, value in headers.items():
            result.headers[key] = value
        return result

    def send(req):
        data = payload(req.method, str(req.url))
        return httpx.Response(200, headers=headers, content=data)

    async def fetch(req):
        return send(req)

    base = 'https://q4t.invalid/v1'
    settings = dict(base_url=base, api_key='fixture')
    try:
        if mode == 'standalone':
            api = chat.ChatClient(base)
            api.opener.open = open_response
            turn = api.stored_turn(cid, request, **options)
        elif mode == 'sync':
            transport = httpx.Client(transport=httpx.MockTransport(send))
            with openai.OpenAI(http_client=transport, **settings) as api:
                turn = sdk.restore_stored_turn(api, cid, request, validator=validator, **options)
        else:
            transport = httpx.AsyncClient(transport=httpx.MockTransport(fetch))
            async with openai.AsyncOpenAI(http_client=transport, **settings) as api:
                turn = await sdk.restore_stored_turn_async(api, cid, request, validator=validator, **options)
    except ValueError as exc:
        outcome = str(exc)
    else:
        assert turn['history_id'] == tag and turn['messages'] == row['stored'], (row['verdict'], turn['messages'])
        assert turn['completion'].finish_reason == row['finish']
        assert turn['completion'].message == json.loads(row['wire'][0])['choices'][0]['message']
        outcome = turn["completion"].finish_reason
    assert request == row['request']
    return [len(gets), outcome]


async def main():
    fixtures = json.load(sys.stdin)
    modes = ('standalone',) if len(sys.argv) == 2 else ('sync', 'async')
    tag = 'python' if len(sys.argv) == 2 else 'python-' + openai.__version__
    return {tag: {mode: {k: await read(mode, v) for k, v in fixtures.items()} for mode in modes}}


print(json.dumps(asyncio.run(main())))
