"""Capture official SDK bodies in memory, without a listener or credentials."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.examples import chat_client as chat

spec = json.load(sys.stdin)
wire = []


def receive(request):
    assert request.method == "POST" and request.url.path == "/v1/chat/completions"
    wire.append(json.loads(request.content))
    return httpx.Response(200, json=response)


with openai.OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(receive))) as sdk:
    create = sdk.chat.completions.create
    response = spec["replies"]["refusal"]["reply"]
    for body in spec["inputs"].values():
        create(**body)
    for name, row in spec["replies"].items():
        response = row["reply"]
        result = create(**spec["seed"])
        source = result.model_dump(exclude_unset=True)
        assert source == response, name
        turn = chat.parse_completion(source, preserve_tool_arguments=name == "bad-args")
        if name == "bad-args":
            try:
                chat.append_tool_results([], turn, row["results"])
            except chat.ProtocolError:
                pass
            else:
                raise AssertionError("invalid arguments authorized")
            append = chat.append_tool_errors
        else:
            append = chat.append_tool_results if row["results"] else chat.append_final
        history = deepcopy(spec["seed"]["messages"])
        projected = append(history, turn, *([row["results"]] if row["results"] else []))
        if name == "audio":
            original = history + [result.choices[0].message.model_dump()]
            snapshot = deepcopy(original)
            saved = chat.make_request(original, [])["messages"][-1]
            assert snapshot == original and saved["audio"] == projected[-1]["audio"]
        assert source == response and history == spec["seed"]["messages"]
        create(model=response["model"], messages=projected)
print(json.dumps(dict(tag="python-" + openai.__version__, wire=wire)))
