"""Mock GETs with the bundled stdlib reader and both official SDK interfaces."""
import asyncio
from email.message import Message
import io
import json
from pathlib import Path
import sys
import urllib.error
from urllib.parse import parse_qsl, urlsplit

root = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
sys.path[:0] = [str(Path(sys.argv[1]).resolve()), str(root)]
from tools.examples import chat_client as chat

assert Path(chat.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
tests = json.load(sys.stdin)
reports = {}


class Trace:
    def __init__(self, case):
        self.case = case
        self.requests = []

    def send(self, method, path):
        url = urlsplit(str(path))
        query = parse_qsl(url.query, keep_blank_values=True)
        index = len(self.requests)
        self.requests.append([method, dict(query)])
        assert method == 'GET' and url.netloc == 'q4t.invalid'
        assert url.path == f"/v1/chat/completions/{self.case['id']}/messages"
        step = self.case['steps'][index]
        assert sorted(query) == sorted(step['query'].items())
        return step

    def stdlib(self, request, timeout):
        assert timeout > 0
        step = self.send(request.method, request.full_url)
        response = io.BytesIO(step['body'].encode())
        response.status = step['status']
        response.headers = Message()
        for k,v in step['headers'].items():
            response.headers[k] = v
        if response.status != 200:
            raise urllib.error.HTTPError(request.full_url, response.status, 'denied',
                                         response.headers, response)
        return response

    def sdk(self, request):
        if self.case.get('cancel') and len(self.requests)==2:
            self.send(request.method,request.url)
            raise asyncio.CancelledError
        step = self.send(request.method,request.url)
        response = httpx.Response(step['status'], content=step['body'].encode(), headers=step['headers'])

        # HTTPX infers a length from content= even when chunked was requested.
        response.headers = httpx.Headers(step['headers'])
        assert dict(response.headers) == step['headers']
        return response

    async def fetch(self, request):
        return self.sdk(request)


async def one(mode, name, case):
    trace = Trace(case)
    opts = dict(page_size=case['size'],expected_count=case['count'],shrink_on_pressure=case['shrink'],require_history_id=case['strict'])
    endpoint = 'https://q4t.invalid/v1'
    if mode=='stdlib':
        api = chat.ChatClient(endpoint, api_key='fixture')
        api.opener.open = trace.stdlib
        errors = (chat.RemoteError,)
    else:
        opts['validator'] = validator
        errors = (openai.APIStatusError,)
    try:
        if mode=='stdlib':
            result = api.stored_messages(case['id'], **opts)
        elif mode=='sync':
            client = httpx.Client(transport=httpx.MockTransport(trace.sdk))
            with openai.OpenAI(base_url=endpoint, api_key='fixture', http_client=client) as api:
                result = restore_stored_history(api, case['id'], **opts)
        else:
            client = httpx.AsyncClient(transport=httpx.MockTransport(trace.fetch))
            async with openai.AsyncOpenAI(base_url=endpoint, api_key='fixture', http_client=client) as api:
                result = await restore_stored_history_async(api, case['id'], **opts)
    except errors as exc:
        outcome = str(exc.status if mode=='stdlib' else exc.status_code)
        assert outcome == str(case['steps'][-1]['status'])
    except ValueError:
        outcome = 'invalid'
    except asyncio.CancelledError:
        outcome = 'cancel'
    else:
        assert result == case['original']
        outcome = 'ok'
    if mode!='stdlib':
        assert api.max_retries == 2
    assert outcome==case['outcome'] and len(trace.requests)==len(case['steps']), (mode,name,outcome,trace.requests)
    return dict(outcome=outcome,requests=trace.requests)


async def run():
    for mode in modes:
        reports[mode] = {}
        for name,case in tests.items():
            reports[mode][name] = await one(mode,name,case)


if len(sys.argv)==2:
    modes = ['stdlib']
    version = 'python'
else:
    import openai
    if openai.__version__.startswith('2.'):
        import httpx
    else:
        import httpx2 as httpx
    sys.path.append(sys.argv[2])
    from tools.serve_chat_storage.python_client import (
        restore_stored_history, restore_stored_history_async, stored_messages_validator)
    validator = stored_messages_validator()
    modes = ['sync','async']
    version = 'python-' + openai.__version__
asyncio.run(run())
print(json.dumps({version:reports}))
