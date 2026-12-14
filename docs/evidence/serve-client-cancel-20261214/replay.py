"""Replay native acceptance and unknown credentials against one Python reader."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
from urllib.error import HTTPError

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import chat_client as chat

root = Path(__file__).resolve().parents[3]
ack = json.loads((root / 'docs/evidence/serve-admission-20261103/execution/business/production-mtp/inflight-holder-cancel.json').read_bytes())
missing = json.loads((root / 'docs/evidence/serve-pressure-20261103/execution/business/pressure/unknown-cancel.json').read_bytes())
assert ack['status'] == 202 and missing['status'] == 404
sent = dict(request_id='user-1', cancel_token='a' * 64)
api = chat.ChatClient('https://localhost/private/v1', api_key='example-test-only')
res = {}
cases = [
    ('accepted', 202, ack['headers']['Content-Type'], ack['raw']),
    ('parameters', 202, 'application/json; charset=utf-8', ack['raw']),
    ('unknown', 404, 'application/json', missing['raw']),
    ('wrong_status', 200, 'application/json', ack['raw']),
    ('wrong_type', 202, 'text/plain', ack['raw']),
    ('hidden_error', 202, 'application/json', missing['raw']),
    ('empty', 202, 'application/json', '{}'),
    ('false', 202, 'application/json', '{"cancel_requested":false}'),
    ('number', 202, 'application/json', '{"cancel_requested":1}'),
    ('string', 202, 'application/json', '{"cancel_requested":"true"}'),
    ('wrong_id', 202, 'application/json', '{"cancel_requested":true,"request_id":"other"}'),
    ('error_field', 202, 'application/json', '{"cancel_requested":true,"error":null}'),
    ('wrong_shape', 202, 'application/json', '[{"cancel_requested":true}]'),
    ('non_native', 202, 'application/json', '{"status":"cancelling"}'),
    ('duplicate', 202, 'application/json', '{"cancel_requested":false,"cancel_requested":true}'),
    ('oversized', 202, 'application/json', ack['raw'] + ' '*65536),
]
if '--cases' in sys.argv:
    print(json.dumps(cases))
    raise SystemExit
for key, status, mime, raw in cases:
    calls = []

    def capture(request, timeout):
        assert request.full_url == 'https://localhost/private/v1/requests/cancel'
        assert request.get_method() == 'POST' and json.loads(request.data) == sent
        calls.append(request.full_url)
        reply = BytesIO(raw.encode())
        reply.headers, reply.status = Message(), status
        reply.headers['Content-Type'] = mime
        reply.headers['X-Request-Id'] = ack['headers']['X-Request-Id']
        if status == 404:
            raise HTTPError(request.full_url, status, 'unknown', reply.headers, reply)
        return reply

    api.opener.open = capture
    try:
        api.cancel(dict(sent, messages=[dict(role='user', content='private')]))
        res[key] = 'accepted'
    except chat.ProtocolError:
        res[key] = 'invalid'
    except chat.RemoteError:
        res[key] = 'remote'
    assert len(calls) == 1
print(json.dumps(res, indent=2))
