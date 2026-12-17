"""Only the retry crosses the network. First transport attempt is lost before send."""
import asyncio
import hashlib
import json
import ssl
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

p = json.load(sys.stdin)
assert p['sdk']=='python-'+openai.__version__
assert p['url'].startswith('https://127.0.0.1:')
context = ssl.create_default_context(cafile=p['ca'])


async def run(sync):
    def outbound(req):
        assert str(req.url)==p['url']+case['path'] and case['method']==req.method
        assert (json.loads(req.content) if req.content else None)==case['body']
        count = req.headers.get_list('x-stainless-retry-count')
        assert count==[str(len(attempts))] and len(attempts)<2
        attempts.append(dict(path=case['path'], method=req.method, count=count[0],
                             sha256=hashlib.sha256(req.content).hexdigest()))
        if len(attempts)==1:
            raise httpx.ReadError('lost before send', request=req)

    async def sending(req):
        outbound(req)

    http = (httpx.Client if sync else httpx.AsyncClient)(
        event_hooks={'request':[outbound if sync else sending]}, verify=context,
        trust_env=False, follow_redirects=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key=p['token'], http_client=http, base_url=p['url']+'/v1', max_retries=2, timeout=6)
    results = {}
    try:
        v = sdk.vector_stores
        store, file = p['store'], p['file']
        for name, case in p['cases'].items():
            attempts = []
            body = case['body'] or {}
            submit = {
                'create':lambda:v.create(**body),
                'rename':lambda:v.update(store, **body),
                'attach':lambda:v.files.create(store, **body),
                'change':lambda:v.files.update(file, vector_store_id=store, **body),
                'batch':lambda:v.file_batches.create(store, **body),
                'detach':lambda:v.files.delete(file, vector_store_id=store),
                'erase':lambda:v.delete(store),
            }[name]
            try:
                call = submit()
                if not sync:
                    await call
                raise AssertionError('write accepted '+name)
            except openai.APIStatusError as err:
                assert err.status_code==409 and err.code=='stored_write_outcome_unknown',(name,err)
                assert err.response.headers.get_list('x-should-retry')==['false']
                assert len(attempts)==2
                results[name] = dict(attempts=attempts, status=err.status_code,
                                     stop=err.response.headers['x-should-retry'], code=err.code)
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


async def main():
    print(json.dumps(dict(version=openai.__version__,
                          reports=dict(sync=await run(True), **{'async':await run(False)}))))


asyncio.run(main())
