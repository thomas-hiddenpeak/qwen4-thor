"""Replay sealed project record responses through both official Python client modes."""
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

spec = importlib.util.spec_from_file_location("reader", sys.argv[1])
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)
spec = importlib.util.spec_from_file_location("program", Path(sys.argv[1]).with_name("program_client.py"))
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)


def transport(row, calls):
    def handle(request):
        assert request.url.host == "q4t.invalid" and not request.url.query
        if request.method == "POST":
            assert request.url.path == "/v1/responses"
            assert json.loads(request.content) == row["request"]
            if row["request"]["stream"]:
                key, mime = "stream", "text/event-stream"
            else:
                key, mime = "resource", "application/json"
        else:
            assert request.method == "GET"
            assert request.url.path == "/v1/responses/" + row["id"]
            key, mime = "stored", "application/json"
        calls.append(request.method)
        return httpx.Response(200, content=row[key].encode(), headers={"content-type": mime})

    return httpx.MockTransport(handle)


def create(api, body):
    named = ("model", "input", "stream")
    return api.responses.with_raw_response.create(
        **{k: body[k] for k in named},
        extra_body={k: v for k, v in body.items() if k not in named})


def dispatch(raw, row):
    value = raw.parse(to=program.ProgramResponse)
    try:
        return reader.read_response_resource(value, request=row["request"])
    except reader.ResponseStreamProtocolError:
        return None


def recover(api, identifier):
    return api.responses.with_raw_response.retrieve(identifier).parse(to=program.ProgramResponse)


async def recover_async(api, identifier):
    raw = await api.responses.with_raw_response.retrieve(identifier)
    return raw.parse(to=program.ProgramResponse)


def options(api, row, cursor, retrieve):
    params = dict(request=row["request"], cursor=cursor)
    if row["recover"]:
        params["retrieve_stored"] = lambda identifier: retrieve(api, identifier)
    return params


def result(response, cursor, calls, row):
    item = dict(calls=calls, position=cursor.sequence_number, bound=cursor.response_id)
    if response is None:
        return item
    if "resource" in row:
        parent, child = response.output
        item.update(id=response.id, parent=parent.call_id, caller=child.caller.caller_id,
                    child=child.call_id, tool=child.name, arguments=child.arguments)
    else:
        item.update(id=response.id, status=response.status, text=response.output_text,
                    inputs=response.usage.input_tokens, outputs=response.usage.output_tokens,
                    total=response.usage.total_tokens)
    return item


async def check(rows):
    settings = dict(api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0)
    checks = {}
    for name, row in rows.items():
        calls = []
        cursor = reader.ResponseStreamCursor()
        with openai.OpenAI(**settings, http_client=httpx.Client(transport=transport(row, calls))) as api:
            raw = create(api, row["request"])
            if "resource" in row:
                terminal = dispatch(raw, row)
            else:
                with raw.parse(to=openai.Stream[program.ProgramStreamEvent]) as events:
                    try:
                        terminal = reader.read_response_terminal(
                            events, **options(api, row, cursor, recover))
                    except reader.ResponseStreamProtocolError:
                        terminal = None
        sync = result(terminal, cursor, calls, row)
        calls = []
        cursor = reader.ResponseStreamCursor()
        http = httpx.AsyncClient(transport=transport(row, calls))
        async with openai.AsyncOpenAI(**settings, http_client=http) as api:
            raw = await create(api, row["request"])
            if "resource" in row:
                terminal = dispatch(raw, row)
            else:
                async with raw.parse(to=openai.AsyncStream[program.ProgramStreamEvent]) as events:
                    try:
                        terminal = await reader.read_response_terminal_async(
                            events, **options(api, row, cursor, recover_async))
                    except reader.ResponseStreamProtocolError:
                        terminal = None
        checks[name] = dict(sync=sync, asynchronous=result(terminal, cursor, calls, row))
    return checks


if __name__ == "__main__":
    print(json.dumps(dict(version=openai.__version__, cases=asyncio.run(check(json.load(sys.stdin))))))
