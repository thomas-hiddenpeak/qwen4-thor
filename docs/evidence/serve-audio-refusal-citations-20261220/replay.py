"""Replay the two captured message pages and request bodies in memory."""
import gzip
import io
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.examples import chat_client as chat

wire = json.loads(gzip.decompress((HERE/"https.json.gz").read_bytes()))["wire"]
observed = []
calls = []


def receive(request):
    path = "/v1/chat/completions"
    assert request.url.host == "fixture.invalid"
    calls.append(request.method)
    if request.method == "GET":
        assert request.url.path == f"{path}/{turn.id}/messages"
        return httpx.Response(200, content=raw.encode(), headers={"Content-Type": "application/json"})
    assert request.method == "POST" and request.url.path == path
    body = json.loads(request.content)
    observed.append(body)
    return httpx.Response(200, content=reply, headers={"Content-Type": media})


with openai.OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1", max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(receive))) as client:
    for tag, name in [("short", "short_json"), ("long", "long_sse")]:
        raw = wire[tag+"_messages.wire"]
        reply = wire[name+".wire"].encode()
        stream = tag == "long"
        media = "text/event-stream" if stream else "application/json"
        turn = chat.read_sse(io.BytesIO(reply)) if stream else chat.read_json(io.BytesIO(reply))
        target = client.chat.completions
        page = target.messages.list(turn.id).model_dump(exclude_unset=True)
        assert page == json.loads(raw)
        body = json.loads(wire[name+".request"])
        body["messages"] = chat.restore_stored_messages(turn.id, [page], expected_count=2)
        enable = body.pop("enable_thinking")
        response = target.create(**body, extra_body={"enable_thinking": enable})
        if stream:
            events = [item.model_dump(exclude_unset=True) for item in response]
            assert events == [json.loads(x[5:]) for x in reply.splitlines()
                              if x.startswith(b"data:") and b"[DONE]" not in x]
        else:
            assert response.model_dump(exclude_unset=True) == json.loads(reply)

print(json.dumps(dict(tag="python-"+openai.__version__, calls=calls, sent=observed)))
