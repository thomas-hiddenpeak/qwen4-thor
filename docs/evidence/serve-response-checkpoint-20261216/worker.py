"""Run a single side of the handoff with an installed SDK. No network."""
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

# Public fixture material for the test only.
auth = dict(key=bytes(range(32)), scope='团队/fixture/flow')
Cursor = client.ResponseStreamCursor


def reply(request):
    assert request.url.host == 'q4t.invalid' and request.method == 'GET'
    assert request.url.path == '/v1/responses/' + rid
    assert request.url.params.get('stream') == 'true' and not calls
    assert request.url.params.get('starting_after') == (None if writer else str(row['start']))
    calls.append('GET')
    return httpx.Response(200, content=row['wire'].encode(), headers={'content-type':'text/event-stream'})


def handle(row):
    request = dict(extra_body=row['request'])
    if writer:
        cursor = Cursor(rid)
        with sdk.responses.retrieve(rid, stream=True) as events:
            try:
                client.read_response_terminal(events, cursor=cursor, request=request)
                raise AssertionError('unexpected terminal')
            except client.ResponseStreamProtocolError as exc:
                assert exc.response_id == rid and 'before a terminal' in str(exc)
        assert cursor.sequence_number == row['start']
        return [cursor.sequence_number, cursor.checkpoint(**auth) if signed else None]

    cursor = (Cursor.from_checkpoint(row['token'], response_id=rid, **auth)
              if signed else Cursor(rid, row['start']))
    assert cursor.sequence_number == row['start']
    options = dict(stream=True, starting_after=cursor.sequence_number)
    try:
        with sdk.responses.retrieve(rid, **options) as events:
            answer = client.read_response_terminal(events, request=request, cursor=cursor,
                                                   retrieve_stored=sdk.responses.retrieve)
    except client.ResponseStreamProtocolError as exc:
        assert exc.response_id == rid and signed
        assert cursor.checkpoint(**auth) == row['token'] and not cursor.terminal
        return ['reject', cursor.sequence_number, str(exc)]
    assert answer.status == 'completed' and answer.id == rid
    if name == 'resume-release-direct':
        assert answer.output[-1].call_id == 'call_direct'
    if signed:
        done = Cursor.from_checkpoint(cursor.checkpoint(**auth), response_id=rid, **auth)
        assert done.terminal
        try:
            client.read_response_terminal([], cursor=done, request=request, retrieve_stored=sdk.responses.retrieve)
            raise AssertionError('terminal was read twice')
        except client.ResponseStreamProtocolError as exc:
            assert exc.response_id == rid and 'after terminal' in str(exc)
    return ['accept', cursor.sequence_number, 'closed' if signed else 'numeric']


writer = sys.argv[2] == 'write'
signed = sys.argv[3] == 'signed'
result = {}
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(reply))) as sdk:
    for name, row in json.load(sys.stdin).items():
        calls = []
        rid = row['id']
        result[name] = handle(row)
        assert calls == ['GET']
print(json.dumps(dict(sdk='python-'+openai.__version__, result=result)))
