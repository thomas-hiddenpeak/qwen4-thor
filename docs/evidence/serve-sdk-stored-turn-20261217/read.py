"""Exercise the actual streaming SDK resources with isolated in-memory HTTP transports."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlsplit

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0,str(Path.cwd()))
sys.path.append(sys.argv[1])
from tools.serve_chat_storage.python_client import (
    restore_stored_turn, restore_stored_turn_async, stored_messages_validator)
validator = stored_messages_validator()
tests = json.load(sys.stdin)


async def read(mode, name, case):
    calls = []
    def send(request):
        url = urlsplit(str(request.url))
        i = len(calls)
        assert request.method == 'GET' and url.netloc == 'q4t.invalid'
        assert url.path == '/v1/chat/completions/'+case['id']+('/messages' if i else '')
        calls.append(sorted(parse_qsl(url.query)))
        budget = request.extensions['timeout']
        assert 0 < budget['connect'] <= 1.5 and 0 < budget['read'] <= 30
        if case.get('cancel') == i:
            raise asyncio.CancelledError
        if not i and case['swap']:
            case['request']['messages'] = [] if case['outcome'] == 'ok' else case['original']
        headers={'content-type':'application/json'}
        tag = case['tags'][i]
        if tag:
            headers['x-q4t-chat-history'] = tag
        if not i and name == 'wrong-length':
            headers['content-length'] = '1'
        return httpx.Response(case['statuses'][i], headers=headers, content=case['wire'][i].encode())

    async def fetch(request):
        return send(request)

    settings=dict(base_url='https://q4t.invalid/v1',api_key='fixture',max_retries=2,
                  timeout=httpx.Timeout(45, connect=1.5))
    opts=dict(validator=validator,page_size=case['size'],expected_history_id=case.get('condition'),
              shrink_on_pressure=name=='shrink',timeout=30)
    try:
        if mode == 'sync':
            with openai.OpenAI(http_client=httpx.Client(transport=httpx.MockTransport(send)), **settings) as api:
                turn = restore_stored_turn(api,case['id'],case['request'],**opts)
        else:
            transport = httpx.AsyncClient(transport=httpx.MockTransport(fetch))
            async with openai.AsyncOpenAI(http_client=transport,**settings) as api:
                turn = await restore_stored_turn_async(api,case['id'],case['request'],**opts)
    except openai.APIStatusError as exc:
        outcome = str(exc.status_code)
    except asyncio.CancelledError:
        outcome = 'cancel'
    except ValueError as exc:
        outcome = 'mismatch'
        if case['outcome'] != outcome:
            raise
    else:
        assert turn['messages']==case['original'] and turn['completion'].message['content']==case['answer']
        assert turn['history_id']==case['tag']
        outcome='ok'
    assert api.max_retries == 2 and api.timeout.read == 45 and api.timeout.connect == 1.5
    assert outcome == case['outcome'],(mode,name,outcome)
    return dict(calls=calls,outcome=outcome)


async def main():
    result = {}
    for mode in ('sync','async'):
        result[mode]={name:await read(mode,name,deepcopy(case)) for name,case in tests.items()}
    return result

print(json.dumps({'python-'+openai.__version__:asyncio.run(main())}))
