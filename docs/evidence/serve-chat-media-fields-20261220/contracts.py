"""Check original requests, projected pages and the extracted standalone client."""
from email.message import Message
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
from tools.serve_chat_storage.python_client import stored_messages_validator
from tools.serve_protocol.check_contract import load_validators, strict_json, Validator
from tools.serve_protocol.build_contract import vision_schema

routes = load_validators()
stored = stored_messages_validator()
vision = Validator(vision_schema())
sys.path.insert(0, str(Path(sys.argv[2])/'tools/examples'))
import chat_client as client

assert Path(client.__file__).resolve().is_relative_to(sys.argv[2])
rows = json.load(sys.stdin)
results = dict(chat={}, preflight={}, vision={}, stored={}, python={})
api = client.ChatClient('https://q4t.invalid/v1', api_key='fixture', timeout=10)
for key, example in rows.items():
    body = strict_json(example['request'])
    results['chat'][key] = routes['chat'].is_valid(body)
    results['preflight'][key] = routes['preflight'].is_valid(dict(request=body))
    results['vision'][key] = vision.is_valid(dict(messages=body['messages']))
    results['stored'][key] = stored.is_valid(strict_json(example['page']))

    raw = example['page'].encode()
    original = client.load_json(raw, exact_numbers=True)
    snapshot = client.dump_json(original)
    response = io.BytesIO(raw)
    response.status = 200
    response.headers = Message()
    response.headers['Content-Type'] = 'application/json'
    response.headers['Content-Length'] = str(len(raw))

    def read(action):
        try:
            value = action()
        except client.ProtocolError:
            return False
        assert strict_json(client.dump_json(value)) == body['messages'], key
        return True

    cid = example['id']
    with patch.object(api, '_open', return_value=response) as fetch:
        decision = read(lambda: api.stored_messages(cid, expected_count=1))
        fetch.assert_called_once()
        request = fetch.call_args.args[0]
        assert request.method == 'GET' and request.full_url.split('?')[0].endswith('/' + cid + '/messages')
    assert decision == read(lambda: client.restore_stored_messages(cid, [original], expected_count=1))
    assert client.dump_json(original) == snapshot
    results['python'][key] = decision
print(json.dumps(results))
