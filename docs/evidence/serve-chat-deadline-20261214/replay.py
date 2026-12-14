"""Replay real JSON and SSE bodies with deadline boundaries without a socket."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
import gzip

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat


def cases():
    original = HERE.parent / 'serve-http-pressure-20261214'
    for mode, name in [('json', 'retry.wire'), ('stream', 'stream.wire.gz')]:
        data = (original / name).read_bytes()
        raw = (gzip.decompress(data) if mode == 'stream' else data).decode()
        values = [('min', 1), ('integral', 2.0), ('old_max', 1200000),
                  ('over_old', 1200001), ('max', 10800000), ('null', None),
                  ('bool', True), ('false', False), ('zero', 0), ('negative', -1),
                  ('over', 10800001), ('fraction', 1.5), ('text', '1'), ('list', []), ('object', {})]
        yield mode+'_omit', dict(stream=(mode=='stream')), name, raw, '42'
        for i, (label, value) in enumerate(values):
            options = dict(stream=(mode=='stream'), request_timeout_ms=value)
            yield mode+'_'+label, options, name, raw, ('42' if i < 5 else 'invalid')


def fixtures():
    for label, patch, name, raw, expected in cases():
        body = dict(model='qwen3.8-flash-next', messages=[dict(role='user', content='query')])
        body.update(patch)
        mime = 'application/json' if name == 'retry.wire' else 'text/event-stream'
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
