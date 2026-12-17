"""Check all public POST schemas after local references become OpenAPI components."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus import ROOT, WORK, examples, identity, read, ORIGIN
from tools.serve_protocol.check_contract import Validator, load_validators

spec = json.loads((ROOT/'docs/serve-openapi-bundle-v1.json').read_bytes())
routes = {}
for label, path in [
        ('conversation_create', '/v1/conversations'),
        ('conversation_items_create', '/v1/conversations/{conversation_id}/items'),
        ('responses', '/v1/responses'), ('response_compact', '/v1/responses/compact'),
        ('input_tokens', '/v1/responses/input_tokens')]:
    schema = spec['paths'][path]['post']['requestBody']['content']['application/json']['schema']
    routes[label] = Validator(dict(schema, components=spec['components']))
routes['external_compact'] = load_validators()['response_compact']
outcomes = {}
for key, items in examples():
    original = identity(items)
    for name, route in routes.items():
        body = dict(items=items) if name.startswith('conversation') else dict(model='cpu', input=items)
        valid = route.is_valid(body)
        assert identity(items) == original
        outcomes[name+'/'+key] = valid
prior = {}
for key, row in read(ORIGIN)['native']['records'].items():
    if key != 'seal':
        prior[key] = routes['conversation_items_create'].is_valid(row['body'])
with (WORK/'bundle.json').open('x') as stream:
    json.dump(dict(rows=outcomes, prior=prior), stream)
print(len(outcomes), len(prior))
