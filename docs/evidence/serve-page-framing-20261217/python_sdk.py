import asyncio
import json
import sys
import time
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0,sys.argv[1])
from tools.serve_responses.files_client import iter_file_pages, iter_file_pages_async

async def run(spec, mode):
    trace, replies, stamps=[], [], []
    timer=None
    def dispatch(req):
        nonlocal timer
        assert req.url.path=='/p/v1/files' and req.method=='GET' and req.headers['authorization']=='Bearer mock'
        limit='4' if trace else '8'
        assert dict(req.url.params)==dict(limit=limit,order='asc',after='file_1',purpose='evals')
        trace.append(limit)
        stamps.append(time.monotonic_ns())
        first=len(trace)==1
        if first and spec['cancel']:
            timer=asyncio.get_running_loop().call_later(0.025,asyncio.current_task().cancel)
        response=httpx.Response(503 if first and not spec["page"] else 200,headers=spec['headers'] if first else {'content-type':'application/json'},
                                content=spec['raw'] if first else spec['success'])
        fields=spec['headers'] if first else {'content-type':'application/json'}
        response.headers=httpx.Headers(fields)
        assert dict(response.headers)==fields
        replies.append(response)
        return response
    options=dict(api_key='mock',base_url='https://offline.invalid/p/v1')
    query=dict(limit=8,order='asc',after='file_1',purpose='evals')
    try:
        if mode=='sync':
            with openai.OpenAI(**options,http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as c:
                pages=list(iter_file_pages(c,**query))
        else:
            async with openai.AsyncOpenAI(**options,http_client=httpx.AsyncClient(transport=httpx.MockTransport(dispatch))) as c:
                pages=[p async for p in iter_file_pages_async(c,**query)]
        assert pages==[json.loads(spec['success'])]
        result='ok'
    except openai.APIStatusError as error:
        assert error.status_code==503
        result='503'
    except ValueError:
        result="invalid"
    except asyncio.CancelledError:
        assert spec['cancel']
        result='cancel'
    finally:
        if timer:timer.cancel()
    assert c.max_retries==2 and all(r.is_closed for r in replies)
    return dict(trace=trace,result=result,elapsed=(stamps[1]-stamps[0])/1e6 if len(stamps)>1 else None)

tests=json.load(sys.stdin)
reports={mode:{name:asyncio.run(run(spec,mode)) for name,spec in tests.items()
               if not (mode=='sync' and spec['cancel'])} for mode in ('sync','async')}
print(json.dumps(dict(version=openai.__version__,reports=reports)))
