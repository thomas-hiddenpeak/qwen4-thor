"""Exercise both Python clients in memory, including typed previous-turn proposals."""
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
baseline = sys.argv[2] == 'before'


def prepare(case, asynchronous):
    calls = []
    rid, body = case['id'], case['request']
    prev = json.loads(case['prior'])['id']
    cursor = reader.ResponseStreamCursor(rid, 5 if case['mode'] == 'suffix' else None)

    def handle(request):
        assert request.url.host == 'q4t.invalid' and not request.url.query
        if not calls:
            assert request.method == 'GET' and request.url.path == '/v1/responses/' + prev
            calls.append('prior')
            return httpx.Response(200, json=json.loads(case['prior']))
        calls.append(request.method)
        if request.method == 'POST':
            assert calls == ['prior', 'POST'] and request.url.path == '/v1/responses'
            assert json.loads(request.content) == body
            return httpx.Response(200, content=case['stream'].encode(), headers={'content-type': 'text/event-stream'})
        assert request.url.path == '/v1/responses/' + rid and request.method == 'GET'
        assert calls in (['prior', 'GET'], ['prior', 'POST', 'GET'])
        return httpx.Response(200, content=case['saved'].encode(), headers={'content-type': 'application/json'})

    client = httpx.AsyncClient if asynchronous else httpx.Client
    sdk = openai.AsyncOpenAI if asynchronous else openai.OpenAI
    api = sdk(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
              http_client=client(transport=httpx.MockTransport(handle)))
    args = dict(model=body['model'], stream=True, extra_body={k: v for k, v in body.items() if k not in ('model', 'stream')})
    options = dict(response_id=rid, request=body)

    def bind(previous):
        assert reader.read_response_resource(previous, request=case['initial'], response_id=prev) is previous
        proposal = previous.output[-1]
        assert proposal.type == 'mcp_approval_request'
        if not baseline and not case['inline']:
            options['mcp_approval_requests'] = [proposal]

    def report(value):
        if isinstance(value, reader.ResponseStreamProtocolError):
            return ['rejected', value.response_id, calls, cursor.sequence_number]
        assert reader.response_client_calls(value, **options) == []
        if 'text' in body:
            assert reader.response_structured_text(value, **options) == value.output[-1].content[0].text
        return [value.status, value.id, calls, cursor.sequence_number]

    return api, args, options, cursor, bind, report


def sync(case):
    api, args, options, cursor, bind, report = prepare(case, False)
    with api:
        bind(api.responses.retrieve(json.loads(case['prior'])['id']))
        try:
            if case['mode'] == 'json':
                value = api.responses.retrieve(case['id'])
                return report(reader.read_response_resource(value, **options))
            with api.responses.create(**args) as stream:
                return report(reader.read_response_terminal(stream, cursor=cursor,
                              retrieve_stored=api.responses.retrieve, **options))
        except reader.ResponseStreamProtocolError as exc:
            return report(exc)


async def asynchronous(case):
    api, args, options, cursor, bind, report = prepare(case, True)
    async with api:
        bind(await api.responses.retrieve(json.loads(case['prior'])['id']))
        try:
            if case['mode'] == 'json':
                value = await api.responses.retrieve(case['id'])
                return report(reader.read_response_resource(value, **options))
            async with await api.responses.create(**args) as stream:
                return report(await reader.read_response_terminal_async(stream, cursor=cursor,
                              retrieve_stored=api.responses.retrieve, **options))
        except reader.ResponseStreamProtocolError as exc:
            return report(exc)


async def main():
    cases = {}
    for name, case in json.load(sys.stdin).items():
        cases[name] = dict(sync=sync(case), asynchronous=await asynchronous(case))
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
