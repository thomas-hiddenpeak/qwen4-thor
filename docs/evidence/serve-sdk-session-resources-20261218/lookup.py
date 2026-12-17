"""Capture one strictly read-only request from each public receipt method."""
import asyncio
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

data = json.load(sys.stdin)
assert data['sdk']=='python-'+openai.__version__


async def run(sync):
    records = []

    def observe(request):
        head = request.headers.get_list
        attempts.append(dict(method=request.method, url=str(request.url), body=json.loads(request.content),
                             key=head('idempotency-key'), count=head('x-stainless-retry-count'),
                             beta=head('openai-beta'), media=head('content-type')))
        headers = {'content-type':'application/json'}
        if row['status']==409:
            headers['x-should-retry']='false'
        return httpx.Response(row['status'], content=row['reply'].encode(), headers=headers)

    async def send(request):
        return observe(request)

    mock = httpx.MockTransport(observe if sync else send)
    peer = (httpx.Client if sync else httpx.AsyncClient)(transport=mock, trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0, http_client=peer)
    try:
        for row in data['rows']:
            attempts = []
            result = dict(case=row['case'], resource=row['resource'], attempts=attempts)
            target = client
            for part in row['resource'].split('.'):
                target = getattr(target, part)
            fields = row['body'].copy()
            assert fields.pop('q4t_replay_only') is True
            try:
                reply = target(*row['args'], **fields, extra_headers={'Idempotency-Key':row['key']},
                               extra_body={'q4t_replay_only':True})
                if not sync:
                    reply = await reply
                result['identity'] = {key:getattr(reply,key) for key in row['fields']}
                if 'first_id' in row['fields']:
                    result['items'] = [item.id for item in reply.data]
            except openai.APIStatusError as err:
                result.update(status=err.status_code, code=err.code)
            records.append(result)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return records


async def main():
    reports = dict(sync=await run(True), **{'async':await run(False)})
    print(json.dumps(dict(version=openai.__version__, reports=reports)))


asyncio.run(main())
