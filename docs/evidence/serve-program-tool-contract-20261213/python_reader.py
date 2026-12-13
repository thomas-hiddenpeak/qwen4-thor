"""Exercise the documented raw SDK entry in both transports against original wire."""
import asyncio
import gzip
import inspect
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import sys
import tempfile

import openai
from pydantic import TypeAdapter, ValidationError

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2]))
from cases import check_originals, decode, patch_items, records
from tools.serve_responses.program_client import ProgramResponse, ProgramStreamEvent


def inspect_resource(response):
    for obj in response.output:
        if getattr(obj, "caller", None) is not None:
            assert obj.caller.caller_id == next(p.call_id for p in response.output if p.type == "program")
    for tool in response.tools:
        if tool.type == "namespace":
            child, = tool.tools
            assert child.allowed_callers == ["programmatic"]
            if child.type == "function":
                assert child.output_schema["required"] == ["ok", "source"]


def transport(row, calls):
    def reply(request):
        body = row["body"]
        assert request.method == ("GET" if body is None else "POST")
        assert request.url.path == "/v1/responses" + ("/" + row["id"] if body is None else "")
        assert not request.url.query and (json.loads(request.content) if request.content else None) == body
        calls.append(request.method)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream" if body and
                              body["stream"] else "application/json"}, content=row["wire"].encode())
    return httpx.MockTransport(reply)


def request(client, row):
    raw = client.responses.with_raw_response
    if row["action"] == "retrieve":
        return raw.retrieve(row["id"])
    body = row["body"]
    keys = ("model", "input", "stream")
    return raw.create(**{k: body[k] for k in keys}, extra_body={k: v for k, v in body.items() if k not in keys})


def verify(row, payload):
    original, events = decode(row)
    if events:
        assert len(payload) == len(events)
        for item, expected in zip(payload, events):
            assert item.to_dict() == expected, (row["name"], expected["sequence_number"])
            if hasattr(item, "item") and getattr(item.item, "caller", None):
                assert item.item.caller.caller_id == expected["item"]["caller"]["caller_id"]
            if hasattr(item, "response"):
                inspect_resource(item.response)
        response = payload[-1].response
    else:
        response = payload
    assert response.to_dict() == original, row["name"]
    inspect_resource(response)


httpx = import_module(openai.DefaultHttpxClient.__base__.__module__)
SETTINGS = dict(api_key="offline", base_url="https://fixture.invalid/v1",
                max_retries=0, _strict_response_validation=True)


def sync(row):
    calls = []
    with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=transport(row, calls))) as client:
        raw = request(client, row)
        if (row["body"] or {}).get("stream"):
            with raw.parse(to=openai.Stream[ProgramStreamEvent]) as stream:
                verify(row, list(stream))
        else:
            verify(row, raw.parse(to=ProgramResponse))
    assert len(calls) == 1


async def asynchronous(row):
    calls = []
    async with openai.AsyncOpenAI(**SETTINGS, http_client=httpx.AsyncClient(transport=transport(row, calls))) as client:
        raw = await request(client, row)
        streaming = (row["body"] or {}).get("stream")
        result = raw.parse(to=openai.AsyncStream[ProgramStreamEvent] if streaming else ProgramResponse)
        if inspect.isawaitable(result):
            result = await result
        if streaming:
            async with result:
                verify(row, [item async for item in result])
        else:
            verify(row, result)
    assert len(calls) == 1


def load_module(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compare_reader(reader):
    rows = {r["name"]: r for r in records()}
    adapter = TypeAdapter(reader.ProgramResponse)
    result = {}
    for name in ("function", "custom"):
        resource, _ = decode(rows[name])
        try:
            adapter.validate_python(resource, strict=True)
        except ValidationError as exc:
            error = exc.errors()[0]
            result[name] = [error["type"], list(error["loc"])]
        else:
            result[name] = "read"
    resource, _ = decode(rows["function"])
    resource["tools"][1]["tools"][0]["allowed_callers"] = ["invalid"]
    try:
        adapter.validate_python(resource, strict=True)
        result["invalid_nested_mode"] = "accepted"
    except ValidationError as exc:
        result["invalid_nested_mode"] = exc.errors()[0]["type"]
    patch = TypeAdapter(reader.ProgramResponse.model_fields["output"].annotation)
    call, output = patch.validate_python(patch_items(), strict=True)
    result["typed_patch_caller"] = all(getattr(v.caller, "caller_id", None) for v in (call, output))
    return result


def check_compact_installations(rows):
    from tools.serve_responses.compact_client import CompatibleStreamEvent

    # In a combined installation compact streams share the program tool types.
    _, events = decode(next(r for r in rows if r["name"] == "custom"))
    paired = TypeAdapter(CompatibleStreamEvent)
    frame = events[0]
    assert paired.validate_python(frame, strict=True).response.tools[1].tools[0].allowed_callers == ["programmatic"]
    frame["response"]["tools"][1]["tools"][0]["allowed_callers"] = ["invalid"]
    try:
        paired.validate_python(frame, strict=True)
    except ValidationError:
        pass
    else:
        raise AssertionError("paired reader admitted an invalid namespace caller mode")

    # Standalone compact-only distributions still read pre-program namespace records.
    original = HERE.parent / "serve-tool-identity-business-20261112/business-03/namespace-custom.wire.gz"
    wire = gzip.decompress(original.read_bytes())
    first = next(json.loads(line[5:]) for line in wire.splitlines() if line.startswith(b"data: {"))
    root = HERE.parents[2]
    with tempfile.TemporaryDirectory(dir=root / "build") as temp:
        file = Path(temp) / "compact_client.py"
        shutil.copyfile(root / "tools/serve_responses" / file.name, file)
        standalone = load_module("q4t_standalone_compact", file)
        event = TypeAdapter(standalone.CompatibleStreamEvent).validate_python(first, strict=True)
        assert event.response.tools[0].tools[0].name == "raw"


def run():
    rows = records()
    check_originals(rows)
    check_compact_installations(rows)
    for row in rows:
        sync(row)
        asyncio.run(asynchronous(row))
    items = patch_items()
    typed = TypeAdapter(ProgramResponse.model_fields["output"].annotation).validate_python(items, strict=True)
    for obj, original in zip(typed, items, strict=True):
        assert obj.caller.caller_id == original["caller"]["caller_id"] and obj.to_dict() == original
    return dict(version=openai.__version__, native_types=ProgramResponse is openai.types.responses.Response,
                sync=len(rows), asynchronous=len(rows), events_per_transport=sum(len(decode(r)[1]) for r in rows),
                patch_items=len(typed))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        from tools.serve_responses import program_client
        old = load_module("q4t_registered_program", Path(sys.argv[1]))
        print(json.dumps({"version": openai.__version__, "before": compare_reader(old),
                          "after": compare_reader(program_client)}))
    else:
        print(json.dumps(run()))
