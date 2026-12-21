"""Consume checkpoints from Node with installed OpenAI Python SDKs."""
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

fixture = json.load(sys.stdin)
auth = dict(key=bytes(range(32)),scope="project/docs")


async def run(sync):
    results = {}
    def get(req):
        assert req.url.host=="q4t.invalid" and req.method=="GET" and req.content==b""
        assert req.url.path == "/v1/responses/"+rid
        params = {"beta":"true"} if beta else {}
        if action!="lookup":
            params["stream"]="true"
        if action=="resume":
            params["starting_after"]=str(row["after"])
        assert sorted(req.url.params.multi_items()) == sorted(params.items())
        assert not reads and req.headers.get("x-stainless-retry-count") == "0"
        reads.append(action)
        mime = "application/json" if action=="lookup" else "text/event-stream"
        return httpx.Response(200,content=row["payload"].encode(),headers={"content-type":mime})

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(get),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url="https://q4t.invalid/v1",api_key="fixture",http_client=transport,max_retries=0)
    try:
        for name,row in fixture["rows"].items():
            body, beta, action, rid = row["body"],row["beta"],row["action"],row["rid"]
            saved = fixture["tokens"][row["label"]]
            if "events" in row:
                cursor = None
            elif fixture["live"]:
                cursor = reader.ResponseStreamCursor(rid)
                try:
                    reader.read_response_terminal(fixture["vectors"][row["label"]]["prefix"],request=body,cursor=cursor)
                except reader.ResponseStreamProtocolError as exc:
                    assert "before a terminal" in str(exc)
                else:
                    raise AssertionError(name)
                assert cursor.checkpoint(**auth) == saved
            else:
                cursor = reader.ResponseStreamCursor.from_checkpoint(saved, response_id=rid, **auth)
            reads = []
            try:
                if action=="lookup":
                    select = {"beta":"true"} if beta else {}
                    opts = dict(request=body,cursor=cursor,retrieve_stored=lambda x:
                                sdk.responses.retrieve(x,extra_query=select))
                    if sync:
                        value = reader.read_response_terminal(row.get("events",[]),**opts)
                    else:
                        async def events():
                            for event in row.get("events",[]):
                                yield event
                        value = await reader.read_response_terminal_async(events(),**opts)
                else:
                    read = reader.resume_stored_response if action=="resume" else reader.replay_stored_response
                    if not sync:
                        read = getattr(reader, read.__name__+"_async")
                    value = read(sdk,body,cursor=cursor,beta=beta)
                    if not sync:
                        value = await value
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id==rid
                state = str(exc)
            else:
                assert value.id==rid and value.status=="completed"
                calls = reader.response_client_calls(value,request=body)
                assert len(calls)==1
                state = "delivered"
            results[name]=[reads,state]
            if cursor is not None:
                results[name].extend([cursor.sequence_number,cursor.terminal,cursor.checkpoint(**auth)==saved])
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag="python-"+openai.__version__,sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
