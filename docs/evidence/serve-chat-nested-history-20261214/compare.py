"""Compare affected native plans with archived controls and frozen schemas."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from variants import combined, histories


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def encode(row):
    return json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def plans(binary, batch):
    raw = ('\n'.join(map(encode, batch.values()))+'\n').encode()
    capture = subprocess.check_output([binary], input=raw, timeout=30)
    return dict(zip(batch, map(json.loads, capture.splitlines()), strict=True))


def schemas(official, package):
    from jsonschema import Draft202012Validator as Validator
    def api(document, route):
        schema = document['paths'][route]['post']['requestBody']['content']['application/json']['schema']
        return Validator(dict(components=document['components'], allOf=[schema]))
    docs = ROOT/'docs'
    prior = read(HERE.parent/'serve-chat-tool-presence-20261214/source.json')
    assert digest(official) == prior['official']
    checks = {k:Validator(read(docs/f'serve-{k}-request-v1.schema.json')) for k in ('chat','vision')}
    bundle = read(docs/'serve-openapi-bundle-v1.json')
    checks['official'] = api(read(official), '/chat/completions')
    checks['bundle'] = api(bundle, '/v1/chat/completions')
    checks['preflight'] = api(bundle, '/v1/chat/preflight')
    checks['profile'] = Validator(read(docs/'serve-message-profile-v3.schema.json'))
    for role in ['primary', 'fallback']:
        path = package/'paired'/role/'bundle/engine/declarations/schemas/openapi.json'
        assert digest(path) == prior['published'][role]
        checks[role] = api(read(path), '/v1/chat/completions')
    return checks


def observe(before, after, official, package):
    checks = schemas(official, package)
    rows = combined()
    old = read(HERE/'previous.json.gz')
    assert {k:v['request'] for k,v in old.items()} == histories()
    assert digest(before) == read(HERE.parent/'serve-legacy-strict-20261214/planner.json')['program']
    assert digest(after) == read(HERE/'planner.json')['program']
    # Reuse the original planning results for all unchanged non-legacy branches.
    affected = {k:v for k,v in rows.items() if k not in old or any(
        m.get('function_call') is not None for m in v['messages'])}
    native = plans(after, affected)
    real = plans(before, {k:v for k,v in rows.items() if k.startswith('real/')})
    results = {}
    for key, body in rows.items():
        check = {label:v.is_valid({'request':body} if label == 'preflight' else
                 {'messages':body['messages']} if label == 'profile' else body)
                 for label,v in checks.items()}
        current = native[key] if key in native else old[key]['native']
        result = dict(schemas=check, native=current, reused=key not in native)
        if key in real:
            result['previous_native'] = real[key]
        results[key] = result
    return results


if __name__ == '__main__':
    results = observe(*map(Path, sys.argv[1:]))
    print(encode(results))
