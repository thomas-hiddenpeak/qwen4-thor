"""Use each installed OpenAI package to consume the recorded SSE and GET."""
import asyncio
import json
from pathlib import Path
import runpy
import sys

BASE = Path(__file__).resolve().parents[1]
PROJECT = BASE / "serve-guardian-readers-20261215/registration"
helpers = runpy.run_path(str(PROJECT / "project_stream_python.py"))
reader, program, openai, httpx = (helpers[k] for k in ("reader", "program", "openai", "httpx"))
SETTINGS = dict(api_key="fixture", base_url="https://q4t.invalid/v1", max_retries=0)


def transport(row, calls):
    def handle(request):
        assert request.url.host == "q4t.invalid" and not request.url.query
        calls.append(request.method)
        if request.method == "POST":
            assert calls == ["POST"] and request.url.path == "/v1/responses"
            assert json.loads(request.content) == row["request"]
            return httpx.Response(200, content=row["stream"].encode(),
                                  headers={"content-type": "text/event-stream"})
        assert calls == ["POST", "GET"] and request.url.path == row["path"]
        return httpx.Response(row["status"], content=row["body"].encode(),
                              headers={"content-type": "application/json"})
    return httpx.MockTransport(handle)


def observed(exc, cursor, calls):
    data = dict(calls=calls, position=cursor.sequence_number, bound=cursor.response_id,
                saw_output=cursor.saw_output, exception=type(exc).__name__)
    if isinstance(exc, openai.NotFoundError):
        data.update(status=exc.status_code, code=exc.code, param=exc.param,
                    type=exc.type, body=exc.response.json())
    else:
        assert isinstance(exc, reader.ResponseStreamProtocolError)
    return data


def sync(row):
    cursor, calls = reader.ResponseStreamCursor(), []
    with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=transport(row, calls))) as api:
        raw = helpers["create"](api, row["request"])
        with raw.parse(to=openai.Stream[program.ProgramStreamEvent]) as events:
            try:
                reader.read_response_terminal(events, request=row["request"], cursor=cursor,
                    retrieve_stored=lambda rid: helpers["recover"](api, rid))
            except (openai.NotFoundError, reader.ResponseStreamProtocolError) as exc:
                return observed(exc, cursor, calls)
    raise AssertionError("Unverified lookup was accepted")


async def asynchronous(row):
    cursor, calls = reader.ResponseStreamCursor(), []
    transport_client = httpx.AsyncClient(transport=transport(row, calls))
    async with openai.AsyncOpenAI(**SETTINGS, http_client=transport_client) as api:
        raw = await helpers["create"](api, row["request"])
        async with raw.parse(to=openai.AsyncStream[program.ProgramStreamEvent]) as events:
            try:
                await reader.read_response_terminal_async(events, request=row["request"], cursor=cursor,
                    retrieve_stored=lambda rid: helpers["recover_async"](api, rid))
            except (openai.NotFoundError, reader.ResponseStreamProtocolError) as exc:
                return observed(exc, cursor, calls)
    raise AssertionError("Unverified lookup was accepted")


async def main():
    result = {}
    for name, row in json.load(sys.stdin).items():
        result[name] = dict(sync=sync(row), asynchronous=await asynchronous(row))
    print(json.dumps(dict(version=openai.__version__, cases=result)))


if __name__ == "__main__":
    asyncio.run(main())
