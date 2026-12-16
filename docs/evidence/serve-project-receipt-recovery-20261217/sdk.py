"""One Python SDK call. Do not expose the authorization header in observation files."""
import asyncio
import json
import os
import ssl
import sys
import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as reader

cfg = json.load(sys.stdin)
body, key = cfg["body"], cfg["key"]
url = cfg["url"]
mode = cfg["mode"]
abandon = mode == "abandon"
assert mode in ("sync", "async", "abandon")
offline = url == "https://q4t.invalid/v1"
row = dict(sdk="python-" + openai.__version__, pid=os.getpid(), mode=mode,
           transport="fixture" if offline else "tls")
options = dict(api_key=cfg["token"], base_url=url, timeout=35, max_retries=0)
args = dict(capabilities=cfg["caps"], key=key)


def request(req):
    assert req.method == "POST" and "path" not in row
    assert str(req.url) in (url + "/responses", url + "/responses?beta=true")
    assert req.headers["idempotency-key"] == key
    assert req.headers["x-stainless-retry-count"] == "0"
    expected = body if abandon else dict(body, q4t_replay_only=True)
    assert json.loads(req.content) == expected
    row.update(path=str(req.url).split("/v1/")[1], method=req.method, key=key,
               retry=req.headers["x-stainless-retry-count"], body=req.content.decode())


def headers(rep):
    row.update(status=rep.status_code, mime=rep.headers.get("content-type"),
               request_id=rep.headers.get("x-request-id"))
    assert row["status"] == 200, row
    assert row["mime"].startswith("text/event-stream" if body["stream"] else "application/json")


async def before(req):
    request(req)


async def after(rep):
    headers(rep)


def transport(asynchronous=False):
    opts = dict(trust_env=False, follow_redirects=False,
                event_hooks={"request": [before if asynchronous else request],
                             "response": [after if asynchronous else headers]})
    if offline:
        def send(req):
            mime = "text/event-stream" if body["stream"] else "application/json"
            return httpx.Response(200, stream=httpx.ByteStream(cfg["raw"].encode()),
                                  headers={"content-type": mime})
        opts["transport"] = httpx.MockTransport(send)
    else:
        opts["verify"] = ssl.create_default_context(cafile=cfg["ca"])
    return (httpx.AsyncClient if asynchronous else httpx.Client)(**opts)


def completed(resource):
    assert resource.status == "completed"
    calls = reader.response_client_calls(resource, request=body)
    assert len(calls) == (0 if body["stream"] else 1)
    row["resource"] = resource.model_dump(mode="json", by_alias=True, exclude_unset=True)
    row["selected"] = [c.call_id for c in calls]


async def recover():
    async with openai.AsyncOpenAI(**options, http_client=transport(True)) as client:
        completed(await reader.recover_stored_response_async(client, body, **args))


if mode == "async":
    asyncio.run(recover())
else:
    with openai.OpenAI(**options, http_client=transport()) as client:
        if abandon:
            with client.responses.with_streaming_response.create(
                    **body, extra_headers={"Idempotency-Key": key}) as reply:
                assert not reply.http_response.is_stream_consumed
            assert reply.is_closed and not reply.http_response.is_stream_consumed
            row["closed_unread"] = True
        else:
            completed(reader.recover_stored_response(client, body, **args))
print(json.dumps(row))
