"""Exercise the official SDK with a local response transport and no network."""
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import stream_client as reader


def reply(request):
    assert request.url.host == 'q4t.invalid'
    assert request.method == ('POST' if case['get'] is None else 'GET')
    stream = case['events'] is not None and not calls
    assert request.url.path == '/v1/responses' + ('' if request.method == 'POST' else '/' + rid)
    if request.method == 'GET':
        assert request.url.params.get_list('include[]') == case['get']
        assert (request.url.params.get('stream') == 'true') == stream
        assert request.url.params.get('starting_after') == ('1' if case['resume'] else None)
    else:
        assert json.loads(request.content) == case['request']
    calls.append(request.method)
    if stream:
        data = ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in case['events'])
        return httpx.Response(200, content=data.encode(), headers={'content-type': 'text/event-stream'})
    return httpx.Response(200, json=case['response'])


def run():
    request = case['request']
    stream = case['events'] is not None
    options = dict(request=request, response_id=rid, retrieval_include=case['get'])
    cursor = reader.ResponseStreamCursor(rid, 1 if case['resume'] else None)
    if case['get'] is None:
        source = sdk.responses.create(**request)
    else:
        params = {'starting_after': 1} if case['resume'] else {}
        source = sdk.responses.retrieve(rid, include=case['get'], stream=stream, **params)
    lookup = (lambda key: sdk.responses.retrieve(key, include=case['get'])) if case['fallback'] else None
    try:
        if stream:
            with source:
                result = reader.read_response_terminal(source, cursor=cursor, retrieve_stored=lookup, **options)
        else:
            result = reader.read_response_resource(source, **options)
        assert result.id == rid and result.status == case['response']['status']
        decision = 'accepted'
    except reader.ResponseStreamProtocolError as exc:
        assert exc.response_id == rid
        decision = str(exc)
    return [decision, cursor.sequence_number, cursor.terminal, calls]


results = {}
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
    for name, case in json.load(sys.stdin).items():
        calls = []
        rid = case['response']['id']
        try:
            results[name] = run()
        except Exception as exc:
            print('failure', name, type(exc).__name__, file=sys.stderr)
            raise
print(json.dumps(dict(sdk='python-' + openai.__version__, results=results)))
