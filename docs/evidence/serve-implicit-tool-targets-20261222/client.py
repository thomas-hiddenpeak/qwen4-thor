"""Read the original submission or its append receipt without dispatching any write."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / "tools/serve_responses"))
import stream_client as client

samples = json.load(sys.stdin)


async def run(sync):
    log, seen = {}, []

    def handle(req):
        assert req.url.host == "q4t.invalid" and not seen
        seen.append([req.method, req.url.raw_path.decode(), req.headers.get("idempotency-key"),
                     json.loads(req.content) if req.content else None])
        return httpx.Response(200, json=case["reply"])

    async def read(fn, *args, **options):
        if sync:
            return fn(api, *args, **options)
        return await getattr(client, fn.__name__ + "_async")(api, *args, **options)

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
    api = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key="fixture", base_url="https://q4t.invalid/v1",
                                                        max_retries=1, http_client=transport)
    try:
        for name, case in samples["rows"].items():
            source, body = case["source"], case["body"]
            append = case["mode"] == "append"
            for beta in ([False] if append else [False, True]):
                label = ("beta-" if beta else "") + name
                seen.clear()
                saved = deepcopy(case["targets"])
                original = deepcopy(body)
                lookup = dict(key="lookup-" + label, capabilities=samples["capabilities"])
                stage, value = "protocol" if append else "local", None
                try:
                    if case.get("raw_lookup"):
                        await read(client.recover_stored_response, original, beta=beta, **lookup)
                        raise AssertionError("local controls accepted")
                    if append:
                        path = "/v1/conversations/" + case["owner"] + "/items"
                        page = await read(client.recover_stored_write, path, original, **lookup,
                                          stored_tool_items=saved.get("stored_items"))
                        saved["resolved_items"] = page["data"]
                        stage = "binding"
                    checked = client.verified_response_tool_submission(
                        source["resource"], source["results"], original, request=source["request"],
                        response_id=source["resource"]["id"], tool_history=source.get("history"),
                        confirmed_call_ids=source["confirmed"], conversation_id=case.get("owner"),
                        submission_targets=saved)
                    assert checked == body and checked is not original
                    if append:
                        stage, value = "receipt", [item["call_id"] for item in page["data"]]
                    else:
                        stage = "protocol"
                        if case["mode"] == "get":
                            reply = await read(client.retrieve_stored_response, checked, beta=beta,
                                               response_id=case["rid"])
                        else:
                            reply = await read(client.recover_stored_response, checked, beta=beta, **lookup)
                        assert reply.id == case["rid"] and reply.status == "completed"
                        value = json.loads(client.response_structured_text(reply, request=checked))
                        stage = "answer"
                except client.ResponseStreamProtocolError:
                    pass
                assert body == original
                log[label] = [stage, seen.copy(), value]
    finally:
        if sync:
            api.close()
        else:
            await api.close()
    return log


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
