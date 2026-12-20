"""Inspect the two registered OpenAPI declarations without starting a service."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
pub = json.loads((HERE.parent/'serve-combined-delivery-20261217/issued.json').read_bytes())['publication']
pair = Path(sys.argv[1])
result = {}


def read(path, digest):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == digest
    return json.loads(raw)


for role in ('primary', 'fallback'):
    bundle = pair/role/'bundle'
    service = read(bundle/'manifest.json', pub[role])
    engine = read(bundle/'engine/manifest.json', service['engine_manifest_sha256'])
    path = 'declarations/schemas/openapi.json'
    schema = read(bundle/'engine'/path, engine['files'][path])
    methods = {k:sorted(v) for k,v in schema['paths'].items() if k.startswith('/v1/chatkit/sessions')}
    result[role] = dict(manifest=pub[role], engine_manifest=service['engine_manifest_sha256'],
                        openapi=engine['files'][path], operations=methods)
print(json.dumps(result, indent=2))
