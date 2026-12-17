"""Check bounded control replies on injected readers and the built-in framing layer."""
from email.message import Message
import http.client
import io
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.examples.chat_client import ChatClient, ProtocolError, deadline_http

api = ChatClient('https://q4t.invalid/v1')
caps = json.load(sys.stdin)['capabilities']
settings = dict(object='q4t.serve.config', profile='q4t-config-v1',
                protocol_source_sha256=caps['protocol_source_sha256'])
plan = dict(object='q4t.chat.preflight', profile='q4t-preflight-v1', execution_guaranteed=False,
            model=caps['model'], protocol_source_sha256=caps['protocol_source_sha256'], prompt_tokens=2)
operations = [
    ('capabilities', 200, caps, api.capabilities),
    ('config', 200, settings, api.configuration),
    ('chat/preflight', 200, plan, lambda: api.preflight(dict(model=caps['model'], prompt='q'))),
    ('requests/cancel', 202, dict(cancel_requested=True),
     lambda: api.cancel(dict(request_id='request-1', cancel_token='a'*64))),
]


class Transport:
    def makefile(self, mode):
        return io.BytesIO(f'HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\n'
                          f'Content-Length: {length}\r\n\r\n'.encode()+raw)


def send(request, timeout):
    assert request.full_url == 'https://q4t.invalid/v1/'+path
    assert request.method == ('GET' if path in ('config', 'capabilities') else 'POST')
    calls.append(path)
    if mode == 'builtin':
        reader = deadline_http.FramedResponse(Transport())
        reader.begin()
        return reader
    reader = io.BytesIO(raw)
    reader.status, reader.headers = status, Message()
    reader.headers['Content-Type'] = 'application/json'
    reader.headers['Content-Length'] = str(length)
    return reader


api.opener.open = send
observations = []
for path, status, result, run in operations:
    raw = json.dumps(result, ensure_ascii=False).encode()
    for mode in ('builtin', 'injected'):
        for delta in (0, 1, -1):
            length, calls = len(raw)+delta, []
            try:
                assert run() == result
                outcome = 'accepted'
            except (ProtocolError, http.client.IncompleteRead) as error:
                outcome = type(error).__name__
            assert calls == [path]
            observations.append([mode, path, delta, outcome, len(calls)])
print(json.dumps(observations))
