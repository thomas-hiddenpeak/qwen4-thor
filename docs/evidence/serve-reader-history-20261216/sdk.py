"""Run isolated OpenAI sync and async transports against captured Responses data."""
import asyncio
import inspect
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
import stream_client as reader

def options(create, row):
    allowed = inspect.signature(create).parameters
    request = row['request']
    params = {k:v for k,v in request.items() if k in allowed}
    extra = {k:v for k,v in request.items() if k not in allowed}
    return dict(params, extra_body=extra) if extra else params


SETTINGS = dict(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0)


def transport(row, calls):
    def handle(req):
        assert req.url.host == 'q4t.invalid'
        idx = len(calls)
        assert idx < 4
        calls.append(req.method)
        if idx == 0:
            assert req.method == 'POST' and req.url.path == '/v1/responses'
            assert json.loads(req.content) == row['request'] and not req.url.query
            assert b'private-catalog-marker' not in req.content
        else:
            assert req.method == 'GET' and req.url.path == '/v1/responses/' + row['id']
            if idx == 1:
                assert not req.url.query
            else:
                assert dict(req.url.params) == dict(stream='true', starting_after=str(row['position']), include_obfuscation='false')
        status, data = row['steps'][idx]
        return httpx.Response(status, content=data.encode(),
                              headers={'content-type': 'text/event-stream' if idx != 1 else 'application/json'})
    return httpx.MockTransport(handle)


def failure(cursor, exc, log):
    obs = dict(id=cursor.response_id, position=cursor.sequence_number,
               saw_output=cursor.saw_output, exception=type(exc).__name__)
    if isinstance(exc, openai.APIStatusError):
        obs.update(status=exc.status_code, body=exc.response.json(), code=exc.code)
    log.append(obs)


def params(cursor):
    return dict(response_id=cursor.response_id, stream=True,
                starting_after=cursor.sequence_number, include_obfuscation=False)


def success(cursor, reply, calls, log, row):
    selected = reader.response_client_calls(reply, request=row['request'], tool_history=row['history'])
    assert reply.prompt.version == row['version'] and cursor.sequence_number == row['last']
    assert calls == ['POST', 'GET', 'GET', 'GET']
    assert [e['position'] for e in log] == [row['position']]*2
    assert [c.name for c in selected] == row['tools']
    return dict(calls=calls, failures=log, id=reply.id, position=cursor.sequence_number,
                version=reply.prompt.version, tools=[c.name for c in selected], status=reply.status)


def sync(row):
    cursor, calls, errors = reader.ResponseStreamCursor(), [], []
    with openai.OpenAI(**SETTINGS, http_client=httpx.Client(transport=transport(row, calls))) as api:
        for idx in range(3):
            try:
                if idx == 0:
                    events = api.responses.create(**options(api.responses.create,row))
                else:
                    events = api.responses.retrieve(**params(cursor))
                with events:
                    reply = reader.read_response_terminal(
                        events, cursor=cursor, request=row['request'],
                        tool_history=row['history'], retrieve_stored=api.responses.retrieve if idx == 0 else None)
            except reader.ResponseStreamProtocolError as exc:
                assert str(exc).startswith(row['reason']), exc
                assert idx < 2, exc
                failure(cursor, exc, errors)
            else:
                assert idx == 2
                return success(cursor, reply, calls, errors, row)


async def asynchronous(row):
    cursor, calls, errors = reader.ResponseStreamCursor(), [], []
    client = httpx.AsyncClient(transport=transport(row, calls))
    async with openai.AsyncOpenAI(**SETTINGS, http_client=client) as api:
        for idx in range(3):
            try:
                if idx == 0:
                    events = await api.responses.create(**options(api.responses.create,row))
                else:
                    events = await api.responses.retrieve(**params(cursor))
                async with events:
                    reply = await reader.read_response_terminal_async(
                        events, cursor=cursor, request=row['request'],
                        tool_history=row['history'], retrieve_stored=api.responses.retrieve if idx == 0 else None)
            except reader.ResponseStreamProtocolError as exc:
                assert str(exc).startswith(row['reason']), exc
                assert idx < 2, exc
                failure(cursor, exc, errors)
            else:
                assert idx == 2
                return success(cursor, reply, calls, errors, row)


async def main():
    cases = {}
    for name, row in json.load(sys.stdin).items():
        cases[name] = dict(sync=sync(row), asynchronous=await asynchronous(row))
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


asyncio.run(main())
