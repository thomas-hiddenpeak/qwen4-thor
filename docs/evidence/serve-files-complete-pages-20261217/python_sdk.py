import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses.files_client import iter_file_pages, iter_file_pages_async


class Body(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.gets = self.closed = self.reads = 0

    def __iter__(self):
        for chunk in self.chunks:
            self.reads += 1
            yield chunk

    async def __aiter__(self):
        for chunk in self:
            yield chunk

    def close(self):
        self.closed += 1

    async def aclose(self):
        self.close()


async def run(mode, specs):
    results = {}
    for label, parts in specs.items():
        stream = Body([bytes.fromhex(c) for c in parts])
        limit = 10000 if label == 'full' else 1

        def dispatch(req):
            stream.gets += 1
            assert stream.gets == 1
            assert req.method == 'GET' and req.url.path == '/v1/files'
            assert dict(req.url.params) == {'order':'desc','limit':str(limit)}
            headers = {'content-type':'application/json; charset=utf-8'}
            if label == 'range':
                headers['content-range'] = 'bytes 0-40/128'
            if label == 'media':
                headers['content-type'] = 'application/json; charset=utf-8, text/plain'
            return httpx.Response(206 if label == 'partial' else 200, headers=headers, stream=stream)

        args = dict(api_key='mock', base_url='https://offline.invalid/v1')
        transport = httpx.MockTransport(dispatch)
        try:
            if mode == 'sync':
                with openai.OpenAI(http_client=httpx.Client(transport=transport), **args) as client:
                    pages = list(iter_file_pages(client, limit=limit))
            else:
                async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(transport=transport), **args) as client:
                    pages = [p async for p in iter_file_pages_async(client, limit=limit)]
            assert len(pages) == 1 and len(pages[0]['data']) == limit
            if label in ('single','split','exact'):
                assert pages[0]['data'][0]['filename'] == '资料-🐉.bin'
            result = limit
        except ValueError:
            result = 'rejected'
        assert stream.gets == stream.closed == 1
        results[label] = dict(result=result, reads=stream.reads, gets=stream.gets, closed=stream.closed)
    return results


specs = json.load(sys.stdin)
print(json.dumps(dict(version=openai.__version__,reports={
    mode:asyncio.run(run(mode, specs)) for mode in ('sync','async')})))
