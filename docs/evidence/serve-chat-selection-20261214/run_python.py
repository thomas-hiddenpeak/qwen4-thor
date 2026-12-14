"""Capture both the response status and any executable plan, without running it."""
from base64 import b64decode
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock

sys.path[:0] = [sys.argv[1],str(Path(__file__).resolve().parent)]
import chat_client as client
from selection_cases import cases
rows, tests = cases()
out = {}
for name, case in tests.items():
    source = rows[case['wire']]
    api = client.ChatClient('http://127.0.0.1')
    api.opener = MagicMock()
    raw = b64decode(source['response'])
    response = BytesIO(raw)
    response.status = source['status']
    response.headers = Message()
    response.headers['Content-Type'] = source['media']
    api.opener.open.return_value = response
    sink = BytesIO()
    try:
        answer = api.complete(case['request'],sink=sink.write)
        result = answer.finish_reason
        if result in ('function_call','tool_calls'):
            calls = client.prepare_tool_calls(answer,{'read_project_record':lambda args:None})
            result = [p.call_id for p in calls]
    except client.ProtocolError:
        result = 'rejected'
    assert sink.getvalue() == raw and api.opener.open.call_count == 1
    assert json.loads(api.opener.open.call_args.args[0].data) == case['request']
    out[name] = result
print(json.dumps(dict(reader=sha256(Path(client.__file__).read_bytes()).hexdigest(),outcomes=out),indent=2))
