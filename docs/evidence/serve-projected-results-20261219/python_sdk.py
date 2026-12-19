"""Read native pages through the installed SDK and capture subsequent request bodies."""
from copy import deepcopy
import json
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

pages = json.load(sys.stdin)
observed = {}


def receive(request):
    if request.method == "GET":
        assert str(request.url) == "https://q4t.invalid/v1/" + expected
        return httpx.Response(200, json=pages[source]["value"])
    assert request.method == "POST" and str(request.url) == "https://q4t.invalid/v1/responses"
    observed[source]["wire"].append(json.loads(request.content))
    return httpx.Response(200, json=dict(object="response", id="resp_result", status="completed",
                                        model="cpu", output=[]))


with openai.OpenAI(base_url="https://q4t.invalid/v1", api_key="fixture", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(receive),
                                            trust_env=False)) as sdk:
    for source in ("input", "conversation"):
        if source == "input":
            expected = "responses/resp_fixture/input_items?order=asc"
            page = sdk.responses.input_items.list("resp_fixture", order="asc")
        else:
            expected = "conversations/conv_fixture/items?order=asc"
            page = sdk.conversations.items.list("conv_fixture", order="asc")
        saved = [row.model_dump(mode="json", by_alias=True, exclude_unset=True) for row in page.data]
        observed[source] = dict(saved=saved, wire=[])
        for mode in ("explicit", "omitted", "null", "reversed"):
            items = deepcopy(saved)
            if mode != "explicit":
                for row in items[2:]:
                    if mode == "null":
                        row["call_id"] = None
                    else:
                        del row["call_id"]
            if mode == "reversed":
                items[2:] = reversed(items[2:])
            sdk.responses.create(model="cpu", input=items)
print(json.dumps(dict(version=openai.__version__, observed=observed)))
