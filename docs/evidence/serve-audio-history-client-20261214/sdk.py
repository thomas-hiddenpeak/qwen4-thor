"""Replay the exported fixtures on a selected Python SDK without any network."""
import io
import json
from pathlib import Path
import sys

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools/examples"))
import chat_client as chat


def main():
    captures = json.load(sys.stdin)
    sent, ids = [], []

    def respond(request):
        assert request.method == "POST" and request.url.path == "/v1/chat/completions"
        sent.append(json.loads(request.content))
        kind = "text/event-stream" if stream else "application/json"
        return httpx.Response(status, content=raw.encode(), headers={"Content-Type": kind})

    with openai.OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(respond))) as sdk:
        for row in captures["rows"]:
            raw, stream, status = row["raw"], row["stream"], 200
            model = row["model"]
            value = sdk.chat.completions.create(model=model, messages=row["prefix"] or [captures["user"]],
                                                stream=stream)
            if stream:
                with value:
                    chunks = [c for part in value for c in part.choices]
                # Older clients expose a plain dict. Typed deltas in 3.x
                # populate omitted data with None on ID/expiry fragments.
                audio = [c.delta.audio for c in chunks if getattr(c.delta, "audio", None)]
                audio = [d if isinstance(d, dict) else d.model_dump(exclude_unset=True) for d in audio]
                msg = chat.read_sse(io.BytesIO(raw.encode())).message
                assert "".join(d.get("data", "") for d in audio) == msg["audio"]["data"]
                assert chunks[-1].finish_reason == "stop"
                messages = [msg]
            else:
                messages = [choice.message.model_dump() for choice in value.choices]
            assert len(messages) == len(row["expected"])
            for msg, item in zip(messages, row["expected"]):
                assert msg["audio"] == item["message"]["audio"]
                saved = [*row["prefix"], msg, captures["user"]]
                request = chat.make_request(saved, [], stream=False)
                # Also check the SDK's default null fields on the outbound wire.
                stream = False
                for status in ([200, 404] if row["key"] == "07/stored-audio" else [404]):
                    raw = captures["reply" if status == 200 else "missing"]
                    try:
                        result = sdk.chat.completions.create(model=model, messages=request["messages"])
                    except openai.NotFoundError as error:
                        assert status == 404 and error.code == "audio_not_found"
                        assert error.param == "messages[0].audio.id"
                    else:
                        assert status == 200 and result.choices[0].message.content == msg["audio"]["transcript"]
                    body = sent[-1]["messages"]
                    assert body == request["messages"]
                    projected = item["projected"]
                    assert body[:-2] == projected[:-2] and body[-1] == projected[-1]
                    assistant = body[-2]
                    assert "tool_calls" not in assistant
                    assert {k: v for k, v in assistant.items() if k in projected[-2] or v is not None} == projected[-2]
                    assert assistant["audio"] == {"id": msg["audio"]["id"]}
                ids.append(msg["audio"]["id"])
    assert len(sent) == 12
    print(json.dumps(dict(sdk="python-" + openai.__version__, responses=5, projected=ids,
                          history=200, missing=404, requests=len(sent))))


if __name__ == "__main__":
    main()
