"""Exercise the public SDK iterators with recorded SSE and same-ID lookups."""
import asyncio
import importlib.util
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

spec = importlib.util.spec_from_file_location('reader', sys.argv[1])
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def prepare(row, asynchronous):
    calls = []
    cursor = (reader.ResponseStreamCursor(row['id'], row['after']) if row['after'] >= 0
              else reader.ResponseStreamCursor())

    def handle(request):
        assert request.url.host == 'q4t.invalid' and not request.url.query
        calls.append(request.method)
        if request.method == 'POST':
            assert calls == ['POST'] and request.url.path == '/v1/responses'
            assert json.loads(request.content) == row['request']
            content, mime = row['stream'], 'text/event-stream'
        else:
            assert calls == ['POST', 'GET'] and request.url.path == '/v1/responses/' + row['id']
            content, mime = row['saved'], 'application/json'
        return httpx.Response(200, content=content.encode(), headers={'content-type': mime})

    transport = httpx.MockTransport(handle)
    client = httpx.AsyncClient if asynchronous else httpx.Client
    sdk = openai.AsyncOpenAI if asynchronous else openai.OpenAI
    api = sdk(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
              http_client=client(transport=transport))
    keys = ('model', 'input', 'stream')
    body = row['request']
    args = {k: body[k] for k in keys}
    args['extra_body'] = {k: v for k, v in body.items() if k not in keys}
    options = dict(cursor=cursor, request=body, retrieve_stored=api.responses.retrieve)

    def result(item):
        if isinstance(item, reader.ResponseStreamProtocolError):
            status, identifier = 'rejected', item.response_id
        else:
            status, identifier = item.status, item.id
        row_result = [status, identifier, calls, cursor.sequence_number if cursor else None]
        if status != 'rejected' and hasattr(reader, 'response_client_calls'):
            selected = reader.response_client_calls(item, request=body)
            row_result.append([c.call_id for c in selected])
        if status != "rejected" and hasattr(reader, "response_structured_text") and "text" in body:
            row_result.append(reader.response_structured_text(item, request=args))
        return row_result

    return api, args, options, result


def sync(row):
    api, args, options, result = prepare(row, False)
    with api, api.responses.create(**args) as stream:
        try:
            return result(reader.read_response_terminal(stream, **options))
        except reader.ResponseStreamProtocolError as exc:
            return result(exc)


async def asynchronous(row):
    api, args, options, result = prepare(row, True)
    async with api, await api.responses.create(**args) as stream:
        try:
            return result(await reader.read_response_terminal_async(stream, **options))
        except reader.ResponseStreamProtocolError as exc:
            return result(exc)


async def main():
    cases = {}
    for name, row in json.load(sys.stdin).items():
        cases[name] = dict(sync=sync(row), asynchronous=await asynchronous(row))
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
