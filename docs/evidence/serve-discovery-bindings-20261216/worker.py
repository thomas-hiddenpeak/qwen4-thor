"""Offline GET, SSE and interrupted-stream retrieval using the installed SDK."""
import json
from pathlib import Path
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import stream_client as client


def reply(request):
    assert request.url.host == 'q4t.invalid' and request.method == 'GET'
    assert request.url.path == '/v1/responses/' + rid
    stream = request.url.params.get('stream') == 'true'
    assert stream == (not calls and row['wire'] is not None)
    calls.append('GET')
    if not stream:
        return httpx.Response(200, json=row['resource'])
    assert request.url.params.get('starting_after') == (str(start) if start is not None else None)
    return httpx.Response(200, content=row['wire'].encode(), headers={'content-type':'text/event-stream'})


def handle():
    request = dict(extra_body=row['request'])
    cursor = None
    try:
        if row['wire'] is None:
            answer = client.read_response_resource(sdk.responses.retrieve(rid), request=request)
        else:
            cursor = client.ResponseStreamCursor(rid, start) if start is not None else client.ResponseStreamCursor(rid)
            extra = dict(starting_after=start) if start is not None else {}
            with sdk.responses.retrieve(rid, stream=True, **extra) as events:
                answer = client.read_response_terminal(events, request=request, cursor=cursor,
                                                       retrieve_stored=sdk.responses.retrieve)
    except client.ResponseStreamProtocolError as exc:
        assert exc.response_id == rid
        return ['reject', cursor.sequence_number if cursor else None, len(calls), str(exc)]
    assert answer.status == 'completed' and answer.id == rid
    return ['accept', cursor.sequence_number if cursor else None, len(calls)]


result = {}
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
    for name, row in json.load(sys.stdin).items():
        calls = []
        rid, start = row['id'], row['start']
        result[name] = handle()
        assert len(calls) == (2 if name.startswith('stored-') else 1)
print(json.dumps(dict(sdk='python-'+openai.__version__, result=result)))
