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
        assert req.headers.get("openai-beta") == headers.get("OpenAI-Beta")
        stream = not reads
        assert stream or (not replay and mode == "lookup" and len(reads)==1)
        query = {"beta":"true"} if beta else {}
        if stream:
            query["stream"] = "true"
            if not replay and after is not None:
                query["starting_after"] = str(after)
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        if replay:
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
            headers = {"OpenAI-Beta":"responses_multi_agent=v1"} if row["agents"] else {}
            body, mode, beta = row["body"],row["mode"],row["beta"]
            cursor = reader.ResponseStreamCursor(rid,after)
            before = json.dumps(body)
            observed = None
            results[name] = []
            for replay in (False,True):
                reads, traces = [], []
                try:
                    if replay:
                        options = dict(cursor=cursor, observed=observed, beta=beta, multi_agent=row["agents"])
                        value = (reader.replay_stored_response(sdk,body,**options) if sync else
                                 await reader.replay_stored_response_async(sdk,body,**options))
                    elif mode == "lookup":
                        extra = {"beta":"true"} if beta else {}
                        opts = dict(cursor=cursor, request=body, retrieve_stored=lambda x:
                                    sdk.responses.retrieve(x,extra_query=extra, extra_headers=headers))
                        stream = sdk.responses.retrieve(rid,stream=True,extra_query=dict(extra,starting_after=str(after)),extra_headers=headers)
                        if sync:
                            with stream:
                                value = reader.read_response_terminal(stream,**opts)
                        else:
                            async with await stream as events:
                                value = await reader.read_response_terminal_async(events,**opts)
                    else:
                        value = (reader.resume_stored_response(sdk,body,cursor=cursor,beta=beta,multi_agent=row["agents"]) if sync else
                                 await reader.resume_stored_response_async(sdk,body,cursor=cursor,beta=beta,multi_agent=row["agents"]))
                except reader.ResponseStreamProtocolError as e:
                    assert replay and e.response_id == rid, (name,e.response_id,str(e))
                    state = str(e)
                else:
                    assert value.id == rid and value.status == row["status"]
                    state = "delivered"
                    if '/typed' in name:
                        assert reader.response_structured_text(value, request=body) == '{"revision": 792}'
                    if not replay:
                        observed = json.loads(row["saved"]) if name.endswith("-raw") else value
                        if row["remove"]:
                            del observed[row["remove"]]
                        for key, changed in row["change"].items():
                            if isinstance(observed, dict):
                                observed[key] = changed
                            elif key in (observed.model_extra or {}):
                                observed.model_extra[key] = changed
                            else:
                                setattr(observed, key, changed)
                        frozen = repr(observed)
                assert repr(observed) == frozen
                results[name].append([reads,state,cursor.terminal,cursor.sequence_number])
                if replay:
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
