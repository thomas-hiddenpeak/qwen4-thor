"""Run the pinned SDK page reader over a single in-memory GET per case."""
from pathlib import Path
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.append(sys.argv[2])
sys.path.insert(0, sys.argv[1])
from jsonschema import ValidationError
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator
from tools.serve_protocol.check_contract import strict_json

rows = json.load(sys.stdin)
calls = []


def dispatch(request):
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/' + row['id'] + '/messages'
    assert request.url.params.get('order') == 'asc'
    calls.append(name)
    return httpx.Response(200, content=row['page'].encode(), headers={'Content-Type': 'application/json'})


result = {}
validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for name, row in rows.items():
        try:
            page = list_stored_messages(sdk, row['id'], validator=validator, expected_count=1, order='asc')
        except ValidationError:
            result[name] = False
        else:
            assert page == strict_json(row['page'], native_numbers=True)
            result[name] = True
assert calls == list(rows)
print(json.dumps(dict(version=openai.__version__, gets=len(calls), accepted=result)))
