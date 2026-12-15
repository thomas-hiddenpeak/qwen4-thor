"""Check the two Chat projections and identity of reused storage evidence."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DOCS = ROOT / 'docs'
MIX = HERE.parent / 'serve-chat-mixed-history-20261212'
BASE = HERE.parent / 'serve-responses-group-20261215'
sys.path.insert(0, str(ROOT))
from tools.serve_chat_storage.build_contract import definitions


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    previous = read(MIX / 'change-validation.json')
    assert previous['inputs']['src/server/chat_storage.cpp'] == sha(ROOT / 'src/server/chat_storage.cpp')
    trace = MIX / 'http.json.gz'
    assert sha(trace) == previous['artifacts'][str(trace.relative_to(ROOT))]
    first, second = [json.loads(r['body']) for r in read(trace)[3:5]]
    assert first['has_more'] and not second['has_more']
    assert [len(p['data']) for p in (first, second)] == [2, 4]
    assert second['data'][1]['tool_calls'][0]['id'] == second['data'][2]['tool_call_id']
    prior = read(HERE / 'readback.json')
    assert prior['revision'] == 790 and not prior['installed']
    manifests = read(BASE / 'registration/packages.json')
    published = {key: sha(DOCS / file) for key, file in prior['paths'].items()}
    assert published == prior['qualified']
    assert set(prior['packages']) == {'primary', 'fallback'}
    for role, old in prior['packages'].items():
        assert old['manifest_sha256'] == manifests[role]['manifest_sha256']
        assert all(old['schemas'][key] != digest for key, digest in published.items())
    app = read(DOCS / prior['paths']['application'])
    bundle = read(DOCS / prior['paths']['openapi'])
    graph = HERE.parent / 'serve-input-tokens-cpu-20261110/application-types.json'
    assert sha(graph) == app['x-q4t']['type_graph_sha256']
    assert len(app['$defs']) == 4865
    projected = definitions()
    assert len(projected) == 35
    for key, value in projected.items():
        assert app['$defs'][key] == value
    embedded = bundle['components']['schemas']['serve-application-v1.schema.json']['$defs']
    for key in ('chat_input_message', 'stored_chat_message'):
        shape = projected[key]
        prop = shape['properties']['tool_calls']['anyOf'][0]
        assert prop['if']['contains']['required'] == prop['then']['items']['required'] == ['id']
        assert shape['allOf'].count(projected['stored_chat_message']['allOf'][0]) == 1
        # Standalone OpenAPI resolves local refs from the embedded application.
        prefix = '#/components/schemas/serve-application-v1.schema.json/$defs/'
        assert embedded[key] == json.loads(json.dumps(shape).replace('#/$defs/', prefix))
        assert prior['changed'][key]['after'] == hashlib.sha256(
            json.dumps(shape, sort_keys=True).encode()).hexdigest()
    logs = read(HERE / 'checks.json.gz')
    assert 'application schema drift' in logs['before']
    assert 'stale stored Chat definitions: chat_input_message, stored_chat_message' in logs['red-check']
    assert 'FAILED (failures=4)' in logs['red'] and 'FAILED (failures=1)' in logs['red-legacy']
    assert 'Ran 28 tests' in logs['ci'] and 'FAILED (failures=1)' in logs['ci']
    for key, n in [('ci-corrected', 1), ('stored', 5), ('parts', 3), ('history', 11)]:
        assert f'Ran {n} test' in logs[key] and logs[key].rstrip().endswith('OK')
    assert not logs['checked']
    print('L1 verified: 35 shared definitions, two real pages, both package declarations pending.')


if __name__ == '__main__':
    verify()
