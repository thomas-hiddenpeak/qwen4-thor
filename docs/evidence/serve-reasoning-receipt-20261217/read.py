"""Read a recorded POST, replayed SSE or same-ID lookup using a pinned SDK."""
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
    if row['mode'] == 'direct':
        assert request.method == 'POST' and request.url.path == '/v1/responses'
        assert json.loads(request.content) == row['request']
        stream = False
    else:
        assert request.method == 'GET' and request.url.path == '/v1/responses/' + row['id']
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
            if row['mode'] == 'direct':
                response = sdk.responses.create(extra_body=row['request']) if 'tool' in row else sdk.responses.create(**row['request'])
                if 'tool' in row:
                    calls_out = client.response_client_calls(response, request=row['request'])
                    assert len(calls_out) == 1 and calls_out[0].name == row['tool']
                    item = response
                else:
                    item = client.read_response_resource(response, request=row['request'])
                assert item is response
            else:
                opts = {} if row['start'] is None else dict(starting_after=row['start'])
                with sdk.responses.retrieve(row['id'], stream=True, **opts) as events:
                    item = client.read_response_terminal(events, cursor=cursor, request=dict(extra_body=row['request']),
                                                         retrieve_stored=sdk.responses.retrieve)
            assert item.id == row['id'] and item.status == 'completed'
            assert not row['valid'] or 'tool' in row or item.output_text == row['text']
            ok = True
        except client.ResponseStreamProtocolError as exc:
            assert exc.response_id == row['id']
            ok = False
        if name.endswith('-switched') and not ok and row['mode'] == 'lookup':
            assert calls == [True]
            result[name] = [ok, cursor.sequence_number]
            continue
        assert calls == {'direct': [False], 'stream': [True], 'lookup': [True, False]}[row['mode']], name
        result[name] = [ok, cursor.sequence_number]
print(json.dumps(dict(sdk='python-' + openai.__version__, result=result)))
