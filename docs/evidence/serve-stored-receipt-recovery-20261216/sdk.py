"""Exercise the installed Python SDK after a client restart."""
import json
import sys

import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx


def send(request):
    assert request.url.host == "q4t.invalid" and not request.url.query
    assert request.headers["authorization"] == "Bearer fixture"
    print(json.dumps(dict(method=request.method, path=request.url.path,
        retry=request.headers.get("x-stainless-retry-count"),
        key=request.headers.get("idempotency-key"),
        body=request.content.decode())), flush=True)
    result = json.loads(input())
    if result.get("lost"):
        raise httpx.ReadError("Response lost after commit", request=request)
    return httpx.Response(result["status"], content=result["body"].encode(),
                          headers=result["headers"])


data = json.loads(input())
outcomes = []
with openai.OpenAI(max_retries=0, api_key="fixture", base_url="https://q4t.invalid/v1",
                   http_client=httpx.Client(transport=httpx.MockTransport(send))) as sdk:
    for case in data:
        name, ident = case["name"], case["id"]
        options = {"extra_headers": {"Idempotency-Key": case["key"]}}
        if case.get("lookup"):
            options["extra_body"] = {"q4t_replay_only": True}
        try:
            if name == "create":
                result = sdk.conversations.create(metadata=case["metadata"], **options)
            elif name == "append":
                result = sdk.conversations.items.create(ident, items=case["items"], **options)
            elif name == "read":
                result = sdk.conversations.retrieve(ident)
            else:
                api = sdk.chat.completions if name == "chat" else sdk.conversations
                result = api.update(ident, metadata=case["metadata"], **options)
            outcomes.append(dict(status=200, id=result.data[0].id if name=="append" else result.id))
        except openai.APIConnectionError:
            outcomes.append(dict(lost=True))
        except openai.APIStatusError as exc:
            outcomes.append(dict(status=exc.status_code, code=exc.code))
print(json.dumps(dict(sdk="python-" + openai.__version__, outcomes=outcomes)), flush=True)
