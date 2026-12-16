"""Compare the public bundle against the standalone item rules and recorded cases."""
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(here))
from cases import cases

schema = json.loads((root / 'docs/serve-application-v1.schema.json').read_bytes())
spec = json.loads((root / 'docs/serve-openapi-bundle-v1.json').read_bytes())
endpoints = ['/v1/responses', '/v1/responses/input_tokens', '/v1/responses/compact',
             '/v1/conversations', '/v1/conversations/{conversation_id}/items']
readers = {'input_item': Draft202012Validator({'$defs': schema['$defs'], '$ref': '#/$defs/input_item'})}
for endpoint in endpoints:
    contract = spec['paths'][endpoint]['post']['requestBody']['content']['application/json']['schema']
    readers[endpoint] = Draft202012Validator(dict(components=spec['components'], **contract))
results = {}
for case in cases():
    items = case['items']
    row = {}
    for route, reader in readers.items():
        if route == 'input_item':
            data = items[0]
        elif route.startswith('/v1/conversations'):
            data = dict(items=items)
        else:
            data = dict(input=items, model='qwen3.8-flash-next')
        row[route] = reader.is_valid(data)
    results[case['case']] = row
print(json.dumps(results, indent=2))
