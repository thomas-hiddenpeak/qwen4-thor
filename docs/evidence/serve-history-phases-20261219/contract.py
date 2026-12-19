"""Capture both generated documents with the project's request validator."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from cases import samples
from tools.serve_protocol.check_contract import load_validators, Validator

routes = load_validators()
docs = HERE.parents[2] / 'docs'
bundle = json.loads((docs / 'serve-openapi-bundle-v1.json').read_bytes())
result = {}
for key, path in (('responses', '/v1/responses'), ('input_tokens', '/v1/responses/input_tokens'),
                  ('response_compact', '/v1/responses/compact'),
                  ('conversation_create', '/v1/conversations'),
                  ('conversation_items_create', '/v1/conversations/{conversation_id}/items')):
    schema = bundle['paths'][path]['post']['requestBody']['content']['application/json']['schema']
    bundled = Validator(dict(components=bundle['components'], **schema))
    result[key] = {}
    for label, items in samples():
        body = dict(items=items) if key.startswith('conversation') else dict(input=items, model='cpu')
        original = json.dumps(body)
        actual = routes[key].is_valid(body)
        assert actual == bundled.is_valid(body), (key, label)
        assert original == json.dumps(body)
        result[key][label] = actual
print(json.dumps(result))
