"""One pinned Python SDK, raw SSE from its own in-memory transport."""
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path(sys.argv[1]) / "tools/examples"))
import chat_client as chat


def respond(request):
    assert request.method == "POST" and request.url.path == "/v1/chat/completions"
    assert json.loads(request.content) == case["body"]
    sent.append(case["wire"].encode())
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sent[-1])


def validate(value):
    checks.append(value)


registry = dict(read=validate, read_more=validate)
rows = {}
with openai.OpenAI(base_url="https://fixture.invalid/v1", api_key="fixture", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
    for key, case in json.load(sys.stdin).items():
        sent, checks = [], []
        body = case["body"]
        decoded = []
        try:
            for event in sdk.chat.completions.create(**body):
                decoded.append(event.model_dump(exclude_unset=True))
        except openai.APIError as exc:
            assert key == "stream-error" and "fixture interrupted" in str(exc)
            assert decoded == case["events"][:-1]
        else:
            assert key != "stream-error" and decoded == case["events"], key
        assert len(sent) == 1
        try:
            wire = sent[0]
            result = chat.read_sse_chunks([wire[:61], wire[61:]], require_usage=True)
            chat.validate_output_receipts(body, result)
            chat.validate_tool_selection(body, result)
            if result.finish_reason == "stop":
                outcome = result.message["content"]
            else:
                outcome = [call.name for call in chat.prepare_tool_calls(
                    result, registry, custom_validators=registry)]
        except chat.RemoteError as exc:
            outcome = exc.code
        except chat.ProtocolError as exc:
            outcome = str(exc)
        rows[key] = dict(outcome=outcome, validations=len(checks), attempts=len(sent))
print(json.dumps(dict(tag="python-" + openai.__version__, rows=rows)))
