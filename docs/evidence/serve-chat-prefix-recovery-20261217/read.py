"""Run only the extracted Python client with an in-memory transport."""
from copy import deepcopy
from email.message import Message
import io
import json
from pathlib import Path
import sys
import urllib.error

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / 'tools/examples'))
import chat_client as chat

data = json.load(sys.stdin)
caps = chat.read_capabilities(io.BytesIO(data['caps'].encode()), 'qwen3.8-flash-next')
rows = []
for case in data['rows']:
    sent = []

    class Opener:
        def open(self, request, timeout):
            assert request.get_method() == case['method'] and not sent
            assert request.full_url == 'https://q4t.invalid' + case['path']
            assert request.get_header('Authorization') == 'Bearer fixture'
            assert request.get_header('Idempotency-key') == case['key']
            assert (json.loads(request.data) if request.data else None) == case['sent']
            sent.append(case['method'])
            stream = io.BytesIO(case['raw'].encode())
            stream.headers = Message()
            stream.headers['Content-Type'] = case['media']
            stream.status = case['status']
            if stream.status >= 400:
                raise urllib.error.HTTPError(request.full_url, stream.status, 'missing', stream.headers, stream)
            return stream

    api = chat.ChatClient('https://q4t.invalid/v1', api_key='fixture')
    api.opener = Opener()
    body = deepcopy(case['original'])
    prefix = case['prior'].encode() + (b'\xe4\xb8' if case['name'].endswith('cut-utf8') else b'')
    try:
        if case['method'] == 'GET':
            answer = api.stored_completion(case['id'], body, received_sse=prefix)
        else:
            answer = api.recover_stored_completion(body, key=case['key'], capabilities=caps, received_sse=prefix)
        if case.get('format'):
            assert answer.id == case['id']
            outcome = 'match'
        elif answer.finish_reason == 'tool_calls':
            tool, = answer.message['tool_calls']
            assert tool['function'] == dict(name='read_release_record', arguments='{}')
            outcome = tool['id']
        else:
            outcome = answer.message['content']
    except chat.RemoteError as error:
        assert error.status == 409 and error.code == 'stored_write_outcome_unknown'
        outcome = 'unknown'
    except chat.ProtocolError:
        outcome = 'invalid'
    assert body == case['original']
    rows.append(dict(name=case['name'], sent=sent, outcome=outcome))
print(json.dumps(rows))
