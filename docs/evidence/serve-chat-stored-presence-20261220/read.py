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
    validator = sdk.stored_messages_validator()


async def read(mode, row):
    request = deepcopy(row['request'])
    cid, tag = row['id'], row['tag']
    gets = []

    def payload(method, url):
        u = urlsplit(url)
        i = len(gets)
        assert method == 'GET' and u.netloc == 'q4t.invalid' and i < 2
        assert u.path == '/v1/chat/completions/' + cid + ('/messages' if i else '')
        assert parse_qs(u.query).get('q4t_history_id') == ([tag] if i else None)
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
        return httpx.Response(200, headers=headers, content=payload(req.method, str(req.url)))

    async def fetch(req):
        return send(req)

    base = 'https://q4t.invalid/v1'
    settings = dict(base_url=base, api_key='fixture')
    try:
        if mode == 'standalone':
            api = chat.ChatClient(base)
            api.opener.open = open_response
            turn = api.stored_turn(cid, request)
        elif mode == 'sync':
            transport = httpx.Client(transport=httpx.MockTransport(send))
            with openai.OpenAI(http_client=transport, **settings) as api:
                turn = sdk.restore_stored_turn(api, cid, request, validator=validator)
        else:
            transport = httpx.AsyncClient(transport=httpx.MockTransport(fetch))
            async with openai.AsyncOpenAI(http_client=transport, **settings) as api:
                turn = await sdk.restore_stored_turn_async(api, cid, request, validator=validator)
    except chat.ProtocolError as exc:
        outcome = str(exc)
    else:
        assert turn['history_id'] == tag and turn['messages'] == row['stored']
        assert turn['completion'].finish_reason == 'tool_calls'
        assert turn['completion'].message == json.loads(row['wire'][0])['choices'][0]['message']
        outcome = 'read_release'
    assert request == row['request']
    return [len(gets), outcome]


async def main():
    fixtures = json.load(sys.stdin)
    modes = ('standalone',) if len(sys.argv) == 2 else ('sync', 'async')
    tag = 'python' if len(sys.argv) == 2 else 'python-' + openai.__version__
    return {tag: {mode: {k: await read(mode, v) for k, v in fixtures.items()} for mode in modes}}


print(json.dumps(asyncio.run(main())))
