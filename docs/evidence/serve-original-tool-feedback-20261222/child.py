"""Single GET for a global program child. No writes or tools."""
import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / "tools/serve_responses"))
import stream_client as api


async def run(sync, fixture):
    sent, checks = [], {}
    parent, body = fixture["parent"], fixture["body"]
    def handle(req):
        assert req.method == "GET" and req.url.host == "q4t.invalid"
        sent.append(req.url.raw_path.decode())
        return httpx.Response(200, json=fixture["after"])
    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle), trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0, http_client=transport)
    try:
        for beta in (False, True):
            for label, changes in fixture["cases"].items():
                sent.clear()
                original = dict(body, input=[dict(body["input"][0], **changes)])
                state = "local"
                try:
                    saved = api.verified_response_tool_submission(
                        parent, fixture["results"], original, request=fixture["request"], response_id=parent["id"])
                    assert saved == original
                    state = "read"
                    options = dict(response_id=fixture["after"]["id"], beta=beta, tool_history=fixture["history"])
                    reply = (api.retrieve_stored_response(client, saved, **options) if sync else
                             await api.retrieve_stored_response_async(client, saved, **options))
                    assert json.loads(api.response_structured_text(reply, request=saved)) == fixture["answer"]
                    state = "answer"
                except api.ResponseStreamProtocolError as exc:
                    if state == "read":
                        assert "Program child result identity changed" in str(exc) or "Invalid program child result" in str(exc)
                checks[("beta-" if beta else "") + label] = [state, sent.copy()]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return checks


data = json.load(sys.stdin)
print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True, data)),
                      async_=asyncio.run(run(False, data)))))
