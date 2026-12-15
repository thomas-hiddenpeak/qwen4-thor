"""Replay sealed Matroska responses through both official Python client modes."""
import asyncio
import importlib.util
import json
import sys

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

spec = importlib.util.spec_from_file_location("reader", sys.argv[1])
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def transport(row, calls):
    def handle(request):
        assert request.url.host == "q4t.invalid" and not request.url.query
        if request.method == "POST":
            assert request.url.path == "/v1/responses"
            assert json.loads(request.content) == row["request"]
            key, mime = "stream", "text/event-stream"
        else:
            assert request.method == "GET"
            assert request.url.path == "/v1/responses/" + row["id"]
            key, mime = "stored", "application/json"
        calls.append(request.method)
        return httpx.Response(200, content=row[key].encode(), headers={"content-type": mime})

    return httpx.MockTransport(handle)


def create(api, body):
    # Older Python signatures do not name every field supported by this service.
    return api.responses.create(model=body["model"], input=body["input"], stream=True,
                                extra_body={k: v for k, v in body.items()
                                            if k not in ("model", "input", "stream")})


def options(api, row, cursor):
    params = dict(request=row["request"], cursor=cursor)
    if row["recover"]:
        params["retrieve_stored"] = api.responses.retrieve
    return params


def result(response, cursor, calls):
    item = dict(calls=calls, position=cursor.sequence_number, bound=cursor.response_id)
    if response is not None:
        item.update(id=response.id, status=response.status,
                    text=response.output_text, inputs=response.usage.input_tokens,
                    outputs=response.usage.output_tokens, total=response.usage.total_tokens)
    return item


async def check(rows):
    settings = dict(api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0)
    checks = {}
    for name, row in rows.items():
        calls = []
        cursor = reader.ResponseStreamCursor()
        with openai.OpenAI(**settings, http_client=httpx.Client(transport=transport(row, calls))) as api:
            with create(api, row["request"]) as events:
                try:
                    terminal = reader.read_response_terminal(events, **options(api, row, cursor))
                except reader.ResponseStreamProtocolError:
                    terminal = None
        sync = result(terminal, cursor, calls)
        calls = []
        cursor = reader.ResponseStreamCursor()
        http = httpx.AsyncClient(transport=transport(row, calls))
        async with openai.AsyncOpenAI(**settings, http_client=http) as api:
            async with await create(api, row["request"]) as events:
                try:
                    terminal = await reader.read_response_terminal_async(
                        events, **options(api, row, cursor))
                except reader.ResponseStreamProtocolError:
                    terminal = None
        checks[name] = dict(sync=sync, asynchronous=result(terminal, cursor, calls))
    return checks


if __name__ == "__main__":
    print(json.dumps(dict(version=openai.__version__, cases=asyncio.run(check(json.load(sys.stdin))))))
