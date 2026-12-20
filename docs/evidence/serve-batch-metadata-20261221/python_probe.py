"""Offline SDK create and ID readback. Invalid originals must not start a read."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import openai

if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.write_client import read_batch_snapshot, read_batch_snapshot_async, single_write_client

rows = json.load(sys.stdin)


async def run(sync):
    checks = {}
    sent = []
    def dispatch(req):
        sent.append([req.method,req.url.raw_path.decode(),json.loads(req.content) if req.content else None])
        return httpx.Response(200,json=job)
    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(dispatch),trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture',base_url='https://q4t.invalid/v1',http_client=transport)
    try:
        for name,(request,job,valid) in rows.items():
            sent.clear()
            body = deepcopy(request)
            if valid:
                value = single_write_client(client).batches.create(**body)
                result = value if sync else await value
                assert result.metadata==job['metadata'] and result.id==job['id'],name
            read = read_batch_snapshot if sync else read_batch_snapshot_async
            try:
                response = read(client,body,batch_id=job['id'])
                view = response if sync else await response
            except ValueError:
                assert not valid,name
            else:
                assert valid and view==dict(batch=job,files=[]),name
            expected = [['POST','/v1/batches',request],['GET','/v1/batches/'+job['id'],None]] if valid else []
            assert sent==expected and body==request,(name,sent)
            checks[name] = len(sent)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return checks


async def main():
    print(json.dumps(dict(version=openai.__version__,sync=await run(True),async_=await run(False))))


asyncio.run(main())
