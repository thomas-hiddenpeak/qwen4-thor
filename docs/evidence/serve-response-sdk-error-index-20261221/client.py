"""Run real SDK methods over a local memory transport."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1])/"tools/serve_responses"))
from write_client import single_write_client
rows=json.load(sys.stdin)


def call(client,row):
    name,rid=row["action"],row["rid"]
    svc=getattr(client.beta,"responses",None) if row["beta"] else client.responses
    body=row["body"]
    if svc is None or (name=="compact" and not hasattr(svc,"compact")):
        path=row["path"].removeprefix("/v1")
        api=getattr(client,row["method"].lower())
        return "generic",lambda:api(path,cast_to=object,**({"body":body} if body else {}))
    submit=dict(model="cpu",input="revision")
    if body and "unknown_option" in body:
        submit["extra_body"]={"unknown_option":True}
    methods={
        "create":lambda:svc.create(**submit), "compact":lambda:svc.compact(**submit),
        "count":lambda:svc.input_tokens.count(**submit), "get":lambda:svc.retrieve(rid),
        "items":lambda:svc.input_items.list(rid), "cancel":lambda:svc.cancel(rid), "delete":lambda:svc.delete(rid),
    }
    return "resource",methods[name]


async def run(sync):
    result={}
    def handle(req):
        assert req.url.host=="q4t.invalid" and not req.url.fragment and not sent
        assert (json.loads(req.content) if req.content else None)==row["body"]
        assert req.url.raw_path.decode()==row["path"] and req.method==row["method"]
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get("x-stainless-retry-count")])
        headers={"content-type":"application/json","x-request-id":"fixture-request","x-should-retry":"true"}
        return httpx.Response(row["status"],content=row["raw"].encode(),headers=headers)

    transport=(httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle),follow_redirects=False,trust_env=False)
    client=(openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url="https://q4t.invalid/v1",http_client=transport,api_key="fixture",max_retries=2)
    try:
        for key,row in rows.items():
            sent=[]
            once=client.with_options(max_retries=0) if row["method"]=="GET" or key.endswith("/invalid") else single_write_client(client)
            try:
                access,op=call(once,row)
                reply=op()
                if not sync:
                    await reply
            except ValueError as exc:
                assert key.endswith("/guard") and not sent
                assert str(exc)==("Expected a relative SDK resource path" if row["beta"] else "Invalid response ID")
                result[key]=dict(access=access,attempts=sent,exception=type(exc).__name__)
            except openai.APIStatusError as exc:
                assert exc.status_code==row["status"] and exc.response.text==row["raw"]
                assert sent==[[row["method"],row["path"],"0"]]
                result[key]=dict(access=access,attempts=sent,exception=type(exc).__name__,
                    status=exc.status_code,code=exc.code,param=exc.param,error_type=exc.type,
                    trace=exc.request_id)
            else:
                raise AssertionError(key)
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return result


print(json.dumps(dict(tag="python-"+openai.__version__,sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
