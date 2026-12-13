"""Read recorded server replies with each supported official Python SDK."""
import gzip
import json
from pathlib import Path

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx


def main():
    wire = json.loads(gzip.decompress(Path(__file__).with_name("wire.json.gz").read_bytes()))
    seen = []

    def reply(request):
        assert request.url.path == "/v1/" + route
        assert request.method == ("POST" if expected else "GET")
        if expected:
            assert json.loads(request.content) == expected
        seen.append(route)
        content_type = "text/event-stream" if route == "chat/completions" else "application/json"
        return httpx.Response(200, headers={"Content-Type": content_type}, content=raw.encode())

    with openai.OpenAI(api_key="fixture", base_url="https://fixture.invalid/v1", max_retries=0,
                       http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
        expected = None
        route = "capabilities"
        for role in ("previous", "candidate"):
            raw = wire[role]
            item = sdk.get("/" + route, cast_to=object)
            assert item == json.loads(raw)
            assert item["template"]["message_profile"] == "qwen3.8-openai-v4"
        route, raw = "models", wire["catalog"]
        models = sdk.models.list().data
        assert [model.id for model in models] == [r["id"] for r in json.loads(raw)["data"]]
        for task in (wire["migration"], wire["alias"]):
            for index, row in enumerate(task["exchanges"]):
                route, raw = "chat/preflight", row["plan"]
                expected = dict(request=row["request"], include_prompt=False, include_token_ids=False)
                assert sdk.post("/" + route, body=expected, cast_to=object) == json.loads(raw)
                route, raw, expected = "chat/completions", row["stream"], row["request"]
                args = dict(expected)
                extra = {k: args.pop(k) for k in ("chat_template_kwargs", "parse_response",
                    "request_timeout_ms", "request_id", "cancel_token")}
                with sdk.chat.completions.create(**args, extra_body=extra) as stream:
                    events = list(stream)
                assert events and all(e.id == expected["request_id"] and e.model == task["model"] for e in events)
                assert events[-1].usage.total_tokens > 0
                choices = [e.choices[0] for e in events if e.choices]
                if index == 0:
                    calls = [c for item in choices for c in item.delta.tool_calls or []]
                    assert "".join(c.function.name or "" for c in calls if c.function) == "read_project_record"
                    assert calls[0].id == task["exchanges"][1]["request"]["messages"][-1]["tool_call_id"]
                    assert choices[-1].finish_reason == "tool_calls"
                else:
                    assert "".join(item.delta.content or "" for item in choices) == task["final"]["answer"]
                    assert choices[-1].finish_reason == "stop"
    assert len(seen) == 11
    print(json.dumps(dict(sdk="python-" + openai.__version__, routes=seen, models=len(models))))


if __name__ == "__main__":
    main()
