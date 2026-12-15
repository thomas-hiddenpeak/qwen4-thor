"""Observe sync Chat parameters at the SDK's in-process HTTP boundary."""
import inspect
import json
import sys

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx


def captured(request):
    assert request.method == "POST" and str(request.url) == "https://q4t.invalid/v1/chat/completions"
    observed.append(json.loads(request.content))
    return httpx.Response(400, json={"error": {"message": "capture only"}})


observed = []
client = openai.OpenAI(api_key="capture", base_url="https://q4t.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(captured), trust_env=False))
create = client.chat.completions.create
supported = inspect.signature(create).parameters
result = {}
for key, data in json.load(sys.stdin).items():
    kwargs = {name: value for name, value in data.items() if name in supported}
    extra = {name: value for name, value in data.items() if name not in supported}
    if extra:
        kwargs["extra_body"] = extra
    try:
        create(**kwargs)
    except openai.BadRequestError as error:
        assert error.status_code == 400
    else:
        raise AssertionError(key)
    assert len(observed) == 1
    result[key] = dict(body=observed.pop(), extra=sorted(extra))
client.close()
print(json.dumps(dict(version="python-" + openai.__version__, rows=result)))
