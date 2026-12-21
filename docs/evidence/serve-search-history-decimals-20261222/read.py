"""Read effective file search receipts using local SDK in-memory transports."""
import asyncio
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1])/"tools/serve_responses"))
import stream_client as reader
sys.path.insert(0, str(Path(sys.argv[2])/"tools/serve_responses"))
import write_client as pages

cases = json.load(sys.stdin)


async def run(sync):
    records = {}
    def get(req):
        assert req.url.host == "q4t.invalid" and req.method == "GET"
        if not fetched:
            params = dict(order="asc", limit="20")
            if "conversation" in origin:
                assert req.url.path == "/v1/conversations/conv_docs/items"
            else:
                assert req.url.path == "/v1/responses/resp_earlier/input_items"
                if beta:
                    params["beta"] = "true"
            assert sorted(req.url.params.multi_items()) == sorted(params.items())
            assert req.headers['x-stainless-retry-count'] == '0'
            fetched.append(True)
            return httpx.Response(200, content=row["page"].encode(), headers={"content-type":"application/json"})
        assert req.url.path == "/v1/responses/"+rid
        stream = not reads and mode != "get"
        query = dict(stream="true") if stream else {}
        query["include[]"] = "file_search_call.results"
        if beta:
            query.update(beta="true")
        if stream and after is not None:
            query.update(starting_after=str(after))
        assert sorted(req.url.params.multi_items()) == sorted(query.items())
        assert len(reads) == (1 if not stream and mode == "lookup" else 0)
        reads.append(stream)
        return httpx.Response(200, content=row["wire" if stream else "saved"].encode(),
                              headers={"content-type":"text/event-stream" if stream else "application/json"})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(get), trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url="https://q4t.invalid/v1", api_key="fixture", http_client=transport, max_retries=0)
    try:
        for name, row in cases.items():
            rid, after = row["rid"],row["after"]
            body, mode, beta = row["body"],row["mode"],row["beta"]
            origin, fetched = row['origin'], []
            processed = []
            if "conversation" in origin:
                page = pages.read_conversation_item_page if sync else pages.read_conversation_item_page_async
                result = page(sdk, origin["conversation"], order="asc", processed_ids=processed)
            else:
                page = pages.read_response_input_page if sync else pages.read_response_input_page_async
                result = page(sdk, origin["previous_response_id"], order="asc", beta=beta, processed_ids=processed)
            entries = (result if sync else await result)["data"]
            assert fetched == [True] and not processed
            include = ['file_search_call.results']
            options = dict(retrieval_include=include, tool_history=dict(inherited=dict(origin, items=entries)))
            cursor = reader.ResponseStreamCursor(rid, after)
            reads = []
            stage = "read"
            try:
                fetch = reader.retrieve_stored_response if sync else reader.retrieve_stored_response_async
                if mode == "lookup":
                    extra = {"beta":"true"} if beta else {}
                    opts = dict(options, cursor=cursor, request=body, retrieve_stored=lambda x:
                                fetch(sdk,body,response_id=x,beta=beta,**options))
                    source = sdk.responses.retrieve(rid,stream=True,include=include,extra_query=extra)
                    if sync:
                        with source:
                            value = reader.read_response_terminal(source,**opts)
                    else:
                        async with await source as events:
                            value = await reader.read_response_terminal_async(events,**opts)
                elif mode == "get":
                    value = fetch(sdk,body,response_id=rid,beta=beta,**options)
                    if not sync:
                        value = await value
                else:
                    read = reader.resume_stored_response if sync else reader.resume_stored_response_async
                    value = read(sdk,body,cursor=cursor,beta=beta,**options)
                    if not sync:
                        value = await value
                assert value.id == rid and value.status == "completed"
                hits = value.output[0].results
                saved = json.loads(row['saved'])['output'][0]['results']
                assert len(hits) == len(saved)
                for hit, ref in zip(hits, saved):
                    assert (hit.file_id, hit.filename, hit.score, hit.text, hit.attributes) == tuple(
                        ref[k] for k in ('file_id', 'filename', 'score', 'text', 'attributes'))
                outcome = "delivered"
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid
                outcome = stage + "/" + str(exc)
            records[name] = [reads,outcome,cursor.terminal,cursor.sequence_number]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return records


print(json.dumps(dict(tag="python-"+openai.__version__,sync=asyncio.run(run(True)),
                      asynchronous=asyncio.run(run(False)))))
