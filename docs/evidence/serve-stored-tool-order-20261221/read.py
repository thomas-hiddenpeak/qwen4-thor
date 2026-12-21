"""Before and after one explicit, isolated full GET with an installed Python SDK."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / "tools/serve_responses"))
import stream_client as reader

cases = json.load(sys.stdin)


async def run(sync):
    results = {}
    def get(req):
        assert req.method == "GET" and req.url.host == "q4t.invalid"
        assert req.url.path == "/v1/responses/"+rid and req.content == b""
        stream = not reads
        assert stream or (not replay and mode == "lookup" and len(reads)==1)
        query = {"beta":"true"} if beta else {}
        if stream:
            query["stream"] = "true"
            if not replay and after is not None:
                query["starting_after"] = str(after)
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        if replay and row.get("trace"):
            named = not beta or getattr(getattr(sdk,"beta",None),"responses",None) is not None
            traces.append([req.method,req.url.path,query,req.headers.get("x-stainless-retry-count"),
                           "resource" if named else "resource_query"])
        reads.append(stream)
        return httpx.Response(200, content=row["full" if replay else "wire" if stream else "saved"].encode(),
                              headers={"content-type":"text/event-stream" if stream else "application/json"})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(get), trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url="https://q4t.invalid/v1", api_key="fixture", http_client=transport, max_retries=0)
    try:
        for name,row in cases.items():
            rid, after = row["rid"],row["after"]
            body, mode, beta = row["body"],row["mode"],row["beta"]
            cursor = reader.ResponseStreamCursor(rid,after)
            before = json.dumps(body)
            observed = None
            results[name] = []
            for replay in (False,True):
                reads, traces = [], []
                try:
                    if replay:
                        options = dict(cursor=cursor,observed=observed,beta=beta)
                        value = (reader.replay_stored_response(sdk,body,**options) if sync else
                                 await reader.replay_stored_response_async(sdk,body,**options))
                    elif mode == "lookup":
                        extra = {"beta":"true"} if beta else {}
                        opts = dict(cursor=cursor, request=body, retrieve_stored=lambda x:
                                    sdk.responses.retrieve(x,extra_query=extra))
                        stream = sdk.responses.retrieve(rid,stream=True,extra_query=dict(extra,starting_after=str(after)))
                        if sync:
                            with stream:
                                value = reader.read_response_terminal(stream,**opts)
                        else:
                            async with await stream as events:
                                value = await reader.read_response_terminal_async(events,**opts)
                    else:
                        value = (reader.resume_stored_response(sdk,body,cursor=cursor,beta=beta) if sync else
                                 await reader.resume_stored_response_async(sdk,body,cursor=cursor,beta=beta))
                except reader.ResponseStreamProtocolError as e:
                    assert e.response_id == rid, (name,e.response_id)
                    state = str(e)
                else:
                    assert value.id == rid and value.status == "completed"
                    calls = reader.response_client_calls(value,request=body)
                    assert [c.call_id for c in calls] == row["calls"]
                    if calls:
                        assert calls[0].arguments == json.loads(row["saved"])["output"][-1]["arguments"]
                    else:
                        assert reader.response_structured_text(value,request=body) == row["answer"]
                    state = "delivered"
                    if not replay:
                        observed = value
                results[name].append([reads,state,cursor.terminal,cursor.sequence_number])
                if replay and row.get("trace"):
                    results[name].append(traces)
                assert json.dumps(body) == before
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag="python-"+openai.__version__,sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
