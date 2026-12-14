"""Compare an incoming Chat reply with the request actually submitted."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock

sys.path.insert(0,sys.argv[1])
import chat_client as client

def replay(name, mode):
    api = client.ChatClient('http://localhost')
    api.opener = MagicMock()
    stream = name == 'parallel'
    raw = (Path(sys.argv[2])/(name+'.wire')).read_bytes()
    tag = json.loads(raw.splitlines()[0][6:] if stream else raw)
    body = dict(model=tag['model'], request_id=tag['id'], stream=stream,
                messages=[dict(role='user', content='fixture')], n=1)
    response = BytesIO(raw)
    response.status = 200
    response.headers = Message()
    response.headers['Content-Type'] = 'text/event-stream' if stream else 'application/json'
    api.opener.open.return_value = response
    other = dict(request_id='other-request', model='other-model', n=2)
    if mode in other:
        body[mode] = other[mode]
    if mode == 'insert':
        body.pop('request_id')
    sent = dict(body)
    captured = BytesIO()

    def sink(data):
        captured.write(data)
        if mode in other:
            body[mode] = 1 if mode == 'n' else tag[mode if mode == 'model' else 'id']
        elif mode == 'insert':
            body['request_id'] = other['request_id']
        elif mode == 'reset':
            body.clear()

    try:
        turn = api.complete(body, sink=sink)
        plan = client.prepare_tool_calls(turn, {'read_project_record': lambda args: None})
        outcome = [call.arguments['path'] for call in plan]
    except client.ProtocolError:
        outcome = 'ProtocolError'
    api.opener.open.assert_called_once()
    assert json.loads(api.opener.open.call_args.args[0].data) == sent
    assert captured.getvalue() == raw
    return outcome


print(json.dumps({name+'/'+mode: replay(name, mode)
                  for name in ('auto-json', 'parallel')
                  for mode in ('original', 'insert', 'reset', 'model', 'request_id', 'n')}, indent=2))
