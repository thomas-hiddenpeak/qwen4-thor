"""Read a recorded JSON response, replayed SSE or same-ID lookup using a pinned SDK."""
import importlib.util
import json
from pathlib import Path
import sys

import openai

if openai.__version__.startswith("2."):
    import httpx
else:
    import httpx2 as httpx

path = Path(sys.argv[1]) / 'stream_client.py'
spec = importlib.util.spec_from_file_location('reader', path)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


def dispatch(request):
    assert request.url.host == 'q4t.invalid'
    if row['mode'] == 'create':
        assert request.method == 'POST' and request.url.path == '/v1/responses'
        assert json.loads(request.content) == row['request']
    else:
        assert request.method == 'GET' and request.url.path == '/v1/responses/' + row['id']
        assert [v for k,v in request.url.params.multi_items() if k.startswith('include')] == row['include']
    stream = request.url.params.get('stream') == 'true'
    assert request.url.params.get('starting_after') == (
        str(row['start']) if stream and row['start'] is not None else None)
    calls.append(stream)
    return httpx.Response(200, content=row['stream' if stream else 'raw'].encode(),
                          headers={'content-type': 'text/event-stream' if stream else 'application/json'})


result = {}
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for name, row in json.load(sys.stdin).items():
        calls = []
        cursor = client.ResponseStreamCursor(row['id'], row['start'])
        try:
            if row['mode'] == 'create':
                response = sdk.responses.create(**row['request'])
                item = client.read_response_resource(response, request=row['request'])
                assert item is response
            elif row['mode'] == 'direct':
                response = sdk.responses.retrieve(row['id'], include=row['include'])
                projection = dict(retrieval_include=row['include']) if 'retrieval_include' in client.read_response_resource.__code__.co_varnames else {}
                item = client.read_response_resource(response, request=row['request'], **projection)
                assert item is response
            else:
                opts = {} if row['start'] is None else dict(starting_after=row['start'])
                with sdk.responses.retrieve(row['id'], stream=True, include=row['include'], **opts) as events:
                    item = client.read_response_terminal(events, cursor=cursor, request=dict(extra_body=row['request']),
                                                         retrieve_stored=lambda key: sdk.responses.retrieve(key, include=row['include']))
            assert item.id == row['id'] and item.status == 'completed'
            if row['valid']:
                assert [t.type for t in item.output] == row['types']
                if row['answer'] is not None:
                    assert item.output[-1].content[0].text == row['answer']
            ok = True
        except client.ResponseStreamProtocolError as exc:
            assert exc.response_id == row['id']
            ok = False
        assert calls == {'create': [False], 'direct': [False], 'stream': [True], 'lookup': [True, False]}[row['mode']], name
        result[name] = [ok, cursor.sequence_number]
print(json.dumps(dict(sdk='python-' + openai.__version__, result=result)))
