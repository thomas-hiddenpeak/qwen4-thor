"""Exercise sync and async Python SDKs over a bounded in-memory transport."""
import asyncio
import json
from copy import deepcopy
import sys
import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx
sys.path.insert(0, sys.argv[1])
from tools.serve_responses import tool_input_recovery as verify
from tools.serve_responses.stream_client import response_structured_text, _field, ResponseStreamProtocolError

samples = json.load(sys.stdin)


async def run(sync):
    logs = {}
    for label, sample in samples.items():
        for beta in (False, True):
            sent, row = [], deepcopy(sample)

            def handle(req):
                assert req.url.host == "q4t.invalid" and req.method == "GET" and not req.content
                assert len(sent) < 8
                sent.append(req.url.raw_path.decode())
                if label.endswith("/snapshot"):
                    assert req.headers["authorization"] == "Bearer fixture"
                    if len(sent) == 1:
                        api.api_key = "changed"
                        api.base_url = "https://other.invalid/v1"
                        row["proof"]["call_ids"].reverse()
                        row["before"]["items"].clear()
                        row["body"]["input"].clear()
                        row["appends"].clear()
                        source["results"].clear()
                if len(sent) == 1:
                    return httpx.Response(200, json=row["reply"])
                page = row["pages"][len(sent) - 2]
                if page == "disconnect":
                    raise httpx.ReadError("input page lost", request=req)
                return httpx.Response(200, json=page)

            transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
            api = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key="fixture", base_url="https://q4t.invalid/v1",
                                                                 max_retries=2, http_client=transport)
            source = row["source"]
            opts = dict(request=source["request"], response_id=source["resource"]["id"],
                        followup_id=row["rid"], before=row["before"], submission_targets=row["proof"],
                        tool_history=source["history"], mcp_decisions=source.get("review"),
                        confirmed_appends=row.get("appends"), beta=beta, limit=row["limit"], max_pages=row["budget"])
            args = api, source["resource"], source["results"], row["body"]
            try:
                reply = (verify.read_tool_followup(*args, **opts) if sync else
                         await verify.read_tool_followup_async(*args, **opts))
                if "review" in source:
                    call, message = _field(reply, "output")
                    part = _field(message, "content")[0]
                    field = "refusal" if _field(part, "type") == "refusal" else "text"
                    value = [_field(call, "approval_request_id"), _field(call, "status"),
                             _field(part, "type"), _field(part, field)]
                else:
                    value = json.loads(response_structured_text(reply, request=sample["body"]))
            except openai.APIConnectionError:
                value = "disconnect"
            except ResponseStreamProtocolError:
                value = "rejected"
            except ValueError as error:
                if (label != "video/custom-no-status" or type(error) is not ValueError
                        or str(error) != "Unexpected history item"):
                    raise
                value = "rejected"
            finally:
                if sync:
                    api.close()
                else:
                    await api.close()
            logs[("beta-" if beta else "") + label] = [value, sent]
    return logs


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
