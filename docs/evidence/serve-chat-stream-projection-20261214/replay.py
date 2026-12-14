"""Replay real answers, canceled streams and pre-send counterexamples without a socket."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def cases():
    with tarfile.open(HERE.parent / 'serve-mps-client-lifetime-20261214/runs.tar.gz') as tar:
        wires = {f: tar.extractfile('attempt/' + f).read().decode()
                 for f in ['held.wire', 'final.wire', 'python.sse', 'node.sse']}
    for label, mode in [('omitted', {}), ('null', dict(stream=None)), ('false', dict(stream=False))]:
        for suffix, opts in [('default', {}), ('null', dict(stream_options=None))]:
            yield label + '_' + suffix, {**mode, **opts}, 'held.wire', wires['held.wire'], '42'
        for suffix, opts in [('empty', {}), ('usage', dict(include_usage=False))]:
            yield label + '_' + suffix, dict(mode, stream_options=opts), 'held.wire', wires['held.wire'], 'invalid'
    for i, value in enumerate([0, 1, '', 'false', [], {}]):
        yield f'mode_{i}', dict(stream=value), 'held.wire', wires['held.wire'], 'invalid'
    for label, patch in [('parse_null', dict(parse_response=None)), ('parse_1', dict(parse_response=1)),
                         ('non_array', dict(messages='q'))]:
        yield label, patch, 'held.wire', wires['held.wire'], 'invalid'
    for name in ['final.wire', 'python.sse', 'node.sse']:
        yield name, dict(stream=True, stream_options=dict(include_usage=True)), name, wires[name], (
            '42' if name == 'final.wire' else 'explicit_cancel')


def fixtures():
    for label, patch, name, raw, expected in cases():
        body = dict(model='qwen3.8-flash-next', messages=[dict(role='user', content='query')])
        body.update(patch)
        mime = 'application/json' if name == 'held.wire' else 'text/event-stream'
        yield dict(label=label, body=body, mime=mime, raw=raw, expected=expected)


def replay(case):
    api = chat.ChatClient('http://127.0.0.1:1/v1')
    requests = []

    def capture(request, **kwargs):
        requests.append(json.loads(request.data))
        response = BytesIO(case['raw'].encode())
        response.headers, response.status = Message(), 200
        response.headers['Content-Type'] = case['mime']
        return response

    api.opener.open = capture
    try:
        answer = api.complete(case['body'])
        assert answer.finish_reason == 'stop'
        outcome = answer.message['content'].strip()
    except chat.RemoteError as exc:
        assert exc.status == 200 and exc.automatic_retry_safe is False
        outcome = exc.code
    except chat.ProtocolError:
        outcome = 'invalid'
    assert not requests or requests == [case['body']]
    return [outcome, len(requests)]


rows = list(fixtures())
if '--fixtures' in sys.argv:
    print(json.dumps(rows))
else:
    print(json.dumps({row['label']: replay(row) for row in rows}, indent=2))
