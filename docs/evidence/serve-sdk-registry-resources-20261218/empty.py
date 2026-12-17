"""Send only the three zero-byte POSTs to the private CPU gateway fixture."""
import asyncio
import json
import sys
import openai
import httpx2

data = json.load(sys.stdin)
assert data['sdk']=='python-'+openai.__version__
base = 'http://127.0.0.1:'+str(int(data['port']))+'/v1'


async def run(sync):
    peer = (httpx2.Client if sync else httpx2.AsyncClient)(trust_env=False, follow_redirects=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='A'*40, base_url=base, max_retries=2, timeout=4, http_client=peer)
    result = []
    try:
        auto = client.beta.agents.automations
        for method in (auto.pause, auto.resume, auto.invocations.create):
            try:
                reply = method('automation_a')
                if not sync:
                    await reply
                raise AssertionError('unexpected success')
            except openai.APIStatusError as err:
                result.append([err.status_code, err.code, err.response.headers.get_list('x-should-retry')])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


async def main():
    print(json.dumps(dict(sync=await run(True), **{'async':await run(False)})))


asyncio.run(main())
