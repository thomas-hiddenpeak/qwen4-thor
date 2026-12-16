"""Run the actual urllib path from an unpacked client archive over memory IO."""
from hashlib import sha256
import gzip
import http.client
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LIB = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(LIB / 'tools/examples'), str(ROOT / 'tools/examples')]
import chat_client
import deadline_http
from test_deadline_http import DeadlineTests

assert all(Path(m.__file__).is_relative_to(LIB) for m in (chat_client, deadline_http))
original = HERE.parent / 'serve-chat-reply-integrity-20261216/comparison.json.gz'
records = json.loads(gzip.decompress(original.read_bytes()))['after']['cases']
request = dict(model='qwen3.8-flash-next', messages=[dict(role='user', content='q')],
               request_id='operation-1', cancel_token='a' * 64,
               tools=[dict(type='function', function=dict(name='lookup'))])
outputs = {}
for case in records:
    if not case['name'].endswith('-complete'):
        continue
    mode = case['mode']
    media = case['headers'][0][1].encode()
    head = b'HTTP/1.1 %d OK\r\nContent-Type: %s\r\n' % (case['status'], media)
    body = case['raw'].encode()
    length = b'Content-Length: %d\r\n' % len(body)
    chunks = b'Transfer-Encoding: chunked\r\n'
    framed = b'%x\r\n' % len(body) + body + b'\r\n0\r\n'
    raw = {
        'fixed': length + b'\r\n' + body,
        'eof': b'Connection: close\r\n\r\n' + body,
        'chunks': chunks + b'\r\n' + framed + b'X-Counter: 1\r\n\r\n',
        'duplicate': length * 2 + b'\r\n' + body,
        'conflict': length + b'Content-Length: 1\r\n\r\n' + body,
        'signed': b'Content-Length: +%d\r\n\r\n' % len(body) + body,
        'both': length + chunks + b'\r\n' + framed + b'\r\n',
        'multiple-codings': chunks * 2 + b'\r\n' + framed + b'\r\n',
        'unknown': b'Transfer-Encoding: gzip\r\n\r\n' + body,
        'bad-size': chunks + b'\r\n+' + framed + b'\r\n',
        'separator': chunks + b'\r\n' + framed[:-5] + b'xx0\r\n\r\n',
        'last-line': chunks + b'\r\n' + framed + b'\n',
        'range-trailer': chunks + b'\r\n' + framed + b'Content-Range: bytes 0-1/8\r\n\r\n',
    }

    def invoke(client):
        if mode == 'cancel':
            assert client.cancel(request) == {'cancel_requested': True}
        elif mode == 'history':
            assert client.stored_messages('chatcmpl_a') == request['messages']
        else:
            response = client.complete(dict(request, stream=mode == 'sse'))
            assert response.finish_reason == 'tool_calls'
            assert response.message['tool_calls'] == [dict(id='call-0', type='function',
                function=dict(name='lookup', arguments='{"key":"audit"}'))]

    observed = {}
    for name, payload in raw.items():
        fixture = DeadlineTests()
        try:
            fixture.run_request(head + payload, step=0, fragment=37, invoke=invoke)
            outcome = 'accepted'
        except http.client.HTTPException as exc:
            outcome = type(exc).__name__
        assert fixture.peer.closed and all(f.closed for f in fixture.peer.files)
        observed[name] = [sha256(head + payload).hexdigest(), outcome]
    outputs[mode] = observed
print(json.dumps(outputs, indent=2))
