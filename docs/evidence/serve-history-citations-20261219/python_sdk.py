"""Round-trip archived history through official synchronous Python SDK types."""
import json
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

wire = []


def receive(request):
    assert not request.url.query
    if request.method == "GET":
        assert request.url.path == "/v1/responses/resp_history"
    else:
        assert request.method == "POST" and request.url.path == "/v1/responses"
        wire.append(json.loads(request.content))
    return httpx.Response(200, json=response)


with openai.OpenAI(base_url="https://q4t.invalid/v1", api_key="fixture", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(receive),
                                            trust_env=False)) as sdk:
    for item in json.load(sys.stdin):
        response = dict(object="response", id="resp_history", status="completed",
                        model="qwen3.8-flash-next", output=[item])
        original = sdk.responses.retrieve("resp_history").output[0]
        body = original.model_dump(mode="json", by_alias=True, exclude_unset=True)
        sdk.responses.create(model=response["model"], input=[body])
print(json.dumps(dict(version=openai.__version__, wire=wire)))
