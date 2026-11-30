"""Exercise a real Chat tool lookup on the caller's video reference and an independent tenant."""
from contextlib import ExitStack
import hashlib
import json
import re
import ssl
import sys
from urllib.parse import urlsplit

import openai


def run(plan):
    base = urlsplit(plan["base"])
    assert (base.scheme, base.hostname, base.path, base.query, base.fragment) == (
        "https", "127.0.0.1", "/v1", "", "")
    assert base.port and openai.__version__ == "3.55.1"
    rows = []
    def capture(role):
        def receive(response):
            request = response.request
            assert request.url.host == base.hostname and request.url.port == base.port
            assert request.headers["authorization"] == "Bearer " + plan[role]
            raw = response.read()
            assert len(raw) < 40_000
            rows.append(dict(role=role, method=request.method, path=request.url.path, query=request.url.query.decode(),
                             request=json.loads(request.content) if request.content else None,
                             sdk_language=request.headers["x-stainless-lang"],
                             sdk_version=request.headers["x-stainless-package-version"],
                             status=response.status_code, trace=response.headers["x-request-id"],
                             mime=response.headers["content-type"].split(";")[0],
                             reply_sha256=hashlib.sha256(raw).hexdigest(), reply=json.loads(raw)))
        return receive

    with ExitStack() as resources:
        clients = {}
        for role in ("owner", "peer"):
            http = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=plan["ca"]), trust_env=False,
                                             event_hooks={"response": [capture(role)]})
            clients[role] = resources.enter_context(openai.OpenAI(base_url=plan["base"], api_key=plan[role],
                                                   http_client=http, max_retries=0, timeout=45,
                                                   _strict_response_validation=True))
        owner = clients["owner"]
        target = plan["id"]
        assert re.fullmatch("char_[0-9a-f]{32}", target)
        tool_name = "get_video_character"
        tool = {"type": "function", "function": {"name": tool_name, "strict": True,
                "description": "Look up the saved reference character by its ID.",
                "parameters": {"type": "object", "properties": {"id": {"type": "string", "enum": [target]}},
                               "required": ["id"], "additionalProperties": False}}}
        messages = [{"role": "user", "content": "Look up reference " + target +
                     ". Return its saved display name exactly in the name field."}]
        common = dict(model=plan["model"], temperature=0, max_completion_tokens=128, reasoning_effort="none")
        first = owner.chat.completions.create(**common, messages=messages, tools=[tool],
                    tool_choice={"type": "function", "function": {"name": tool_name}})
        choice, = first.choices
        assert choice.finish_reason == "tool_calls"
        call, = choice.message.tool_calls
        assert call.function.name == tool_name and json.loads(call.function.arguments) == {"id": target}
        retrieved = owner.videos.get_character(json.loads(call.function.arguments)["id"])
        resource = retrieved.model_dump(mode="json", by_alias=True, exclude_unset=True)
        assert resource["id"] == target
        messages.extend([{"role": "assistant", "content": None,
                          "tool_calls": [call.model_dump(mode="json", by_alias=True, exclude_unset=True)]},
                         {"role": "tool", "tool_call_id": call.id,
                          "content": json.dumps(resource, ensure_ascii=False)}])
        schema = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"],
                  "additionalProperties": False}
        done = owner.chat.completions.create(**common, tools=[tool], tool_choice="none", messages=messages,
                   response_format={"type": "json_schema", "json_schema": {"name": "video_reference_name",
                                   "strict": True, "schema": schema}})
        choice, = done.choices
        assert choice.finish_reason == "stop" and json.loads(choice.message.content) == {"name": resource["name"]}
        peer = clients["peer"].chat.completions.create(model=plan["model"], temperature=0, max_tokens=32,
                   reasoning_effort="none", messages=[{"role": "user",
                   "content": "Return just the integer product of 6 and 7."}])
        answer = peer.choices[0].message.content.strip()
        assert answer == "42"
        assert [r["status"] for r in rows] == [200] * 4
        return dict(sdk="python-" + openai.__version__, rows=rows, resource=resource,
                    function=tool_name, argument_id=target, resolved=json.loads(choice.message.content),
                    independent=answer)

if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
