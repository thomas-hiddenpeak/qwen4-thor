"""Replay an observed rejection via each generic SDK method and retry policy."""
import asyncio
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

data = json.load(sys.stdin)
base = 'https://q4t.invalid'
unknown = 'stored_write_outcome_unknown'
assert data['sdk'] == 'python-'+openai.__version__


async def run(sync):
    result = []
    attempts = []
    def observe(request):
        assert request.method == row['method'] and str(request.url) == base+row['uri']
        assert request.content == row['body'].encode()
        assert request.headers.get_list('openai-beta') == ([row['beta']] if row['beta'] else [])
        count = request.headers.get_list('x-stainless-retry-count')
        assert count == [str(len(attempts))] and len(attempts)<2
        attempts.append(count[0])
        if len(attempts)==1:
            raise httpx.ReadError('lost initial write',request=request)
        return httpx.Response(row['status'],content=row['wire'].encode(),
                              headers={'content-type':'application/json','x-should-retry':row['stop']})

    async def send(request):
        return observe(request)

    mock = httpx.MockTransport(observe if sync else send)
    peer = (httpx.Client if sync else httpx.AsyncClient)(transport=mock,trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url=base+'/v1',max_retries=2,http_client=peer)
    try:
        for row in data['rows']:
            attempts = []
            path = row['uri'][3:]
            headers = {'OpenAI-Beta':row['beta']} if row['beta'] else {}
            opts = dict(options={'headers':headers},cast_to=object)
            try:
                if row['method']=='POST':
                    response = client.post(path,body=json.loads(row['body']),**opts)
                else:
                    response = client.delete(path,**opts)
                if not sync:
                    await response
                raise AssertionError('successful retry')
            except openai.APIStatusError as err:
                assert err.status_code==409 and err.code==unknown and attempts==['0','1']
                result.append([row['method'],row['uri'],attempts,err.status_code,err.code])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


async def main():
    reports = dict(sync=await run(True), **{'async':await run(False)})
    print(json.dumps(dict(version=openai.__version__,reports=reports)))


asyncio.run(main())
