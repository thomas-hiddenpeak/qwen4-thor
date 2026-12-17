"""Exercise OpenAI and AsyncOpenAI with HTTPX MockTransport only."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses.files_client import iter_file_pages, iter_file_pages_async


class Mock:
    def __init__(self, spec):
        self.spec, self.trace, self.pages, self.responses = spec, [], [], []

    def dispatch(self, request):
        spec = self.spec
        step = spec['calls'][len(self.trace)]
        assert request.method == 'GET' and request.url.path == '/tenant/v1/files'
        query = request.url.params
        assert len(query.multi_items()) == len(step['query']) and dict(query) == step['query'], request.url
        assert not request.read()
        self.trace.append([step['status'], dict(query)])
        if step['status'] is None:
            return None
        headers = {'content-type': spec.get('media', 'application/json'), 'retry-after-ms': '1'}
        if 'retry' in spec:
            headers['x-should-retry'] = spec['retry']
        response = httpx.Response(step['status'], headers=headers, json=step['body'])
        self.responses.append(response)
        return response

    def accept(self, page):
        self.pages.append(deepcopy(page))
        if self.spec.get('mutate'):
            page.update(last_id='caller', has_more=False)
            page['data'][-1].update(id='changed', created_at=2**52)
        return self.spec['result'] in ('stop', 'cancel')

    def verify(self, outcome):
        assert self.spec['result'] == outcome, (outcome, self.spec['result'])
        assert len(self.trace) == len(self.spec['calls']) and self.pages == self.spec['expected']
        assert all(r.is_closed for r in self.responses)
        return dict(trace=self.trace, result=outcome, pages=[[r['id'] for r in p['data']] for p in self.pages])


def sync(spec):
    mock = Mock(spec)
    result = 'complete'
    with openai.OpenAI(api_key='mock', base_url='https://offline.invalid/tenant/v1',
                       http_client=httpx.Client(transport=httpx.MockTransport(mock.dispatch))) as client:
        try:
            if spec.get('raw'):
                client.files.list(**(dict(order='desc') | spec['options']))
            else:
                pages = iter_file_pages(client, **spec['options'])
                for page in pages:
                    if mock.accept(page):
                        pages.close()
                        result = spec['result']
                        break
        except openai.APIStatusError as exc:
            result = exc.code
        except ValueError:
            result = 'invalid'
    return mock.verify(result)


async def asynchronous(spec):
    mock = Mock(spec)
    result = 'complete'
    blocked = asyncio.Event()

    async def dispatch(request):
        response = mock.dispatch(request)
        if response is not None:
            return response
        blocked.set()
        await asyncio.Future()

    async with openai.AsyncOpenAI(api_key='mock', base_url='https://offline.invalid/tenant/v1',
             http_client=httpx.AsyncClient(transport=httpx.MockTransport(dispatch))) as client:
        try:
            if spec.get('raw'):
                await client.files.list(**(dict(order='desc') | spec['options']))
            else:
                pages = iter_file_pages_async(client, **spec['options'])
                if spec.get('async_only'):
                    mock.accept(await anext(pages))
                    pending = asyncio.create_task(anext(pages))
                    await asyncio.wait_for(blocked.wait(), 3)
                    pending.cancel()
                    try:
                        await pending
                    except asyncio.CancelledError:
                        result = 'interrupted'
                    await pages.aclose()
                    return mock.verify(result)
                async for page in pages:
                    if mock.accept(page):
                        await pages.aclose()
                        result = spec['result']
                        break
        except openai.APIStatusError as exc:
            result = exc.code
        except ValueError:
            result = 'invalid'
    return mock.verify(result)


async def main():
    reports = {'sync': {}, 'async': {}}
    for name, spec in json.load(sys.stdin).items():
        try:
            if not spec.get('async_only'):
                reports['sync'][name] = sync(spec)
            reports['async'][name] = await asynchronous(spec)
        except BaseException:
            print('case', name, file=sys.stderr)
            raise
    print(json.dumps(dict(version=openai.__version__, reports=reports)))


asyncio.run(main())
