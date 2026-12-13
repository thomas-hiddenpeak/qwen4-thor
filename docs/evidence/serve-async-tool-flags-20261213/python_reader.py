"""Replay Responses requests through the official strict sync and async clients."""
import asyncio
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import inspect
import json
from pathlib import Path
import sys

import openai
from pydantic import TypeAdapter, ValidationError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.serve_responses.compact_client import CompatibleStreamEvent
from tools.serve_responses.program_client import ProgramResponse, ProgramStreamEvent

httpx = import_module(openai.DefaultHttpxClient.__base__.__module__)
SETTINGS = dict(api_key="offline", base_url="https://fixture.invalid/v1",
                max_retries=0, _strict_response_validation=True)


def operation(client, row):
    raw = client.responses.with_raw_response
    if row["action"] == "retrieve":
        return raw.retrieve(row["id"])
    body = row["body"]
    common = {k: body[k] for k in ("input", "model", "stream") if k in body}
    return raw.create(**common, extra_body={k: v for k, v in body.items() if k not in common})


def check_definition(model, original):
    if model.type == "namespace":
        for obj, data in zip(model.tools, original["tools"], strict=True):
            check_definition(obj, data)
    for wire, attr in (("async", "async_"), ("defer_loading", "defer_loading"),
                       ("output_schema", "output_schema")):
        if wire in original:
            assert getattr(model, attr) == original[wire]


def check_item(model, original):
    if "async" in original:
        assert model.async_ is original["async"]
    if model.type.startswith("tool_search_"):
        assert (model.call_id, model.execution) == (original["call_id"], original["execution"])
        if model.type == "tool_search_output":
            for obj, data in zip(model.tools, original["tools"], strict=True):
                check_definition(obj, data)
        else:
            assert model.arguments == original["arguments"]


def check_resource(model, original):
    assert model.to_dict() == original
    for obj, data in zip(model.tools, original["tools"], strict=True):
        check_definition(obj, data)
    for obj, data in zip(model.output, original["output"], strict=True):
        check_item(obj, data)


def check_event(obj, original):
    assert obj.to_dict() == original
    if hasattr(obj, "item"):
        check_item(obj.item, original["item"])
    if hasattr(obj, "response"):
        check_resource(obj.response, original["response"])


def old_reader(path, rows):
    spec = spec_from_file_location("registered_program", path)
    old = module_from_spec(spec)
    spec.loader.exec_module(old)
    parser = TypeAdapter(old.ProgramResponse)
    result = {}
    for key in ("function-call", "custom-call", "server-function", "server-custom", "client-search"):
        row = next(r for r in rows if r["name"] == key)
        try:
            parsed = parser.validate_python(row["original"], strict=True)
        except ValidationError as err:
            result[key] = [[list(i["loc"]), i["type"]] for i in err.errors()]
        else:
            if key in ("function-call", "custom-call"):
                result[key] = {"wire": parsed.output[0].to_dict()["async"],
                               "attribute": getattr(parsed.output[0], "async_", "missing")}
            else:
                result[key] = "read"
    resource = json.loads(next(r["wire"] for r in rows if r["name"] == "server-function"))
    resource["output"][1]["tools"][0]["tools"][0]["async"] = "later"
    try:
        parser.validate_python(resource, strict=True)
        result["invalid_discovered_async"] = "accepted"
    except ValidationError as err:
        errors = err.errors(include_input=False, include_url=False)
        result["invalid_discovered_async"] = next((issue["type"] for issue in errors
                                                   if issue["loc"][-1] == "async"), errors[0]["type"])
    return result


async def replay(rows):
    paired = TypeAdapter(CompatibleStreamEvent)
    for row in rows:
        stream = bool(row["events"])
        # These historical argument-done frames omit the name carried on the
        # function item. The paired reader exposes that older wire contract.
        event_type = CompatibleStreamEvent if row["name"] == "function-call" else ProgramStreamEvent
        count = 0

        def reply(request):
            nonlocal count
            assert str(request.url) == SETTINGS["base_url"] + "/responses" + (
                "/" + row["id"] if row["action"] == "retrieve" else "")
            assert request.method == ("GET" if row["action"] == "retrieve" else "POST")
            assert (json.loads(request.content) if request.content else None) == row["body"]
            count += 1
            return httpx.Response(200, content=row["wire"].encode(), headers={
                "Content-Type": "text/event-stream" if stream else "application/json"})

        with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=httpx.MockTransport(reply))) as client:
            raw = operation(client, row)
            if stream:
                with raw.parse(to=openai.Stream[event_type]) as events:
                    for obj, data in zip(events, row["events"], strict=True):
                        check_event(obj, data)
            else:
                check_resource(raw.parse(to=ProgramResponse), row["original"])
        async with openai.AsyncOpenAI(**SETTINGS, http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply))) as client:
            raw = await operation(client, row)
            read = raw.parse(to=openai.AsyncStream[event_type] if stream else ProgramResponse)
            if inspect.isawaitable(read):
                read = await read
            if stream:
                async with read:
                    for obj, data in zip([v async for v in read], row["events"], strict=True):
                        check_event(obj, data)
            else:
                check_resource(read, row["original"])
        assert count == 2
        if row["name"] == "server-custom":
            for frame in row["events"]:
                check_event(paired.validate_python(frame, strict=True), frame)
    return dict(version=openai.__version__, sync=len(rows), asynchronous=len(rows),
                events_per_transport=sum(len(row["events"]) for row in rows))


if __name__ == "__main__":
    rows = json.load(sys.stdin)
    result = asyncio.run(replay(rows))
    result["registered"] = old_reader(sys.argv[1], rows)
    print(json.dumps(result))
