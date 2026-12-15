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


async def run(case, asynchronous):
    methods = []
    mode, rid = case['mode'], case['saved']['id']
    def handle(request):
        assert request.url.host == 'q4t.invalid'
        methods.append(request.method)
        if request.method == 'GET':
            assert request.url.path == '/v1/responses/' + rid
            return httpx.Response(200, json=case['saved'])
        assert request.method == 'POST' and request.url.path == '/v1/responses'
        assert json.loads(request.content) == case['request']
        return httpx.Response(200, content=case['stream'].encode(), headers={'content-type': 'text/event-stream'})
    transport = httpx.AsyncClient if asynchronous else httpx.Client
    sdk = openai.AsyncOpenAI if asynchronous else openai.OpenAI
    api = sdk(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
              http_client=transport(transport=httpx.MockTransport(handle)))
    cursor = reader.ResponseStreamCursor(rid, None)
    body = case['request']
    options = dict(request=body) if mode in ('json', 'sse') else {}
    try:
        if mode in ('json', 'legacy'):
            resource = api.responses.retrieve(rid)
            reply = reader.read_response_resource(await resource if asynchronous else resource, **options)
        elif asynchronous:
            async with await api.responses.create(**body) as events:
                reply = await reader.read_response_terminal_async(
                    events, cursor=cursor, retrieve_stored=api.responses.retrieve, **options)
        else:
            with api.responses.create(**body) as events:
                reply = reader.read_response_terminal(events, cursor=cursor, retrieve_stored=api.responses.retrieve, **options)
        assert reply.id == rid and reply.status == case['saved']['status']
        part = next(x for x in reply.output if x.type == 'message').content[0]
        expected = next(x for x in case['saved']['output'] if x['type']=='message')['content'][0]
        assert part.text == expected['text'] and len(part.annotations)==1
        for k,v in expected['annotations'][0].items():
            assert getattr(part.annotations[0],k)==v,k
        ok = True
    except reader.ResponseStreamProtocolError as error:
        assert error.response_id == rid
        ok = False
    finally:
        if asynchronous:
            await api.close()
        else:
            api.close()
    return dict(ok=ok, calls=methods, position=cursor.sequence_number)


async def main():
    cases = {}
    for name, row in json.load(sys.stdin).items():
        for flag in (False, True):
            cases[('async-' if flag else 'sync-') + name] = await run(row, flag)
    print(json.dumps(dict(version=openai.__version__, cases=cases)))


if __name__ == '__main__':
    asyncio.run(main())
