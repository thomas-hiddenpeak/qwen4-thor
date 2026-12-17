"""Capture actual public resource requests in memory with no live network."""
import asyncio
import base64
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

data = json.load(sys.stdin)
assert data['sdk'] == 'python-'+openai.__version__


async def run(sync):
    result = []

    def observe(request):
        attempts.append(dict(method=request.method, url=str(request.url),
                             body=base64.b64encode(request.content).decode(),
                             media=request.headers.get_list('content-type'),
                             beta=request.headers.get_list('openai-beta'),
                             count=request.headers.get_list('x-stainless-retry-count')))
        if len(attempts) == 1:
            raise httpx.ReadError('lost first reply', request=request)
        return httpx.Response(row['status'], content=row['wire'].encode(),
                              headers={'content-type':'application/json',
                                       'x-should-retry':row['stop']})

    async def send(request):
        return observe(request)

    mock = httpx.MockTransport(observe if sync else send)
    peer = (httpx.Client if sync else httpx.AsyncClient)(transport=mock, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2, http_client=peer)
    try:
        for row in data['rows']:
            attempts = []
            name, ident, parents, body = row['call']
            entry = dict(index=row['index'], resource=name, attempts=attempts)
            try:
                target = client
                for part in name.split('.'):
                    target = getattr(target, part)
                body = body.copy()
                for field, value in body.items():
                    if isinstance(value, dict) and 'fixture_file' in value:
                        filename, mime = value['fixture_file']
                        body[field] = (filename, b'q4t fixture', mime)
                response = target(*([ident] if ident else []), **parents, **body)
                if not sync:
                    await response
                raise AssertionError('successful retry')
            except openai.APIStatusError as err:
                entry.update(status=err.status_code, code=err.code)
            except Exception as err:
                entry.update(failure=repr(err))
            result.append(entry)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


async def main():
    reports = dict(sync=await run(True), **{'async':await run(False)})
    print(json.dumps(dict(version=openai.__version__, reports=reports)))


asyncio.run(main())
