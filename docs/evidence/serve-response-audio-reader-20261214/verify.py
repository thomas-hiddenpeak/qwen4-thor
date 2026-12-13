"""Run both source readers again and reconcile the pinned archive, SDKs and schemas."""
import base64
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ARCHIVE, ROOT, cases
from reader import read
from sdk import fixtures


def load(name):
    return json.loads((HERE / (name + '.json')).read_bytes())


def main():
    rows = cases()
    expected = {k: r['valid'] for k, r in rows.items()}
    assert len(expected) == 36 and sum(expected.values()) == 12
    native = json.loads((ARCHIVE / 'execution.json').read_bytes())
    assert native['status'] == 'PASSED'
    full = rows['full']['events']
    payload = rows['stored']['resource']['q4t_audio']
    samples = base64.b64decode(payload['data'], validate=True)
    assert hashlib.sha256(samples).hexdigest() == payload['sha256'] == native['business']['pcm_sha256']
    assert len(samples) == 72960 and len(full) == 24
    assert sum(e['type'] == 'response.audio.delta' for e in full) == 9
    assert len(rows['cancel-replay']['events']) == 33 and len(rows['suffix']['events']) == 15
    assert load('before')['verdicts'] == dict.fromkeys(expected, True)
    packages = load('../serve-observer-mov-release-20261213/registration/packages')
    installed = load('before')['readers']
    assert set(installed) == {'primary', 'fallback'}
    for role, readers in installed.items():
        assert set(readers) == {'tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs')}
        assert all(packages[role]['client_files'][k] == digest for k, digest in readers.items())
    assert read(ROOT / 'tools/serve_responses', 'after') == expected == load('after')
    selected = {k: row['valid'] for k, row in fixtures().items()}
    assert len(selected) == 12 and sum(selected.values()) == 7
    sdk = load('sdk')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert all(row == selected for row in sdk.values())
    assert load('types') == {'compiler': 'Version 5.9.3', 'node-6.34.0': 0, 'node-7.47.0': 0}
    before, after = load('schema-before'), load('schema-after')
    assert len(before) == len(after) == 6
    for key in ('response', 'response_event'):
        for source in (before, after):
            assert source[key] == source['post_' + key] == source['get_' + key]
            assert source[key]['verified'] == (4 if key == 'response' else 24)
        assert len(before[key]['rejected']) == 4 and len(after[key]['rejected']) == 6
        assert set(after[key]['rejected']) - set(before[key]['rejected']) == {
            'bad-data', 'cancelled-with-audio'}
    app = json.loads((ROOT / 'docs/serve-application-v1.schema.json').read_bytes())
    bundle = json.loads((ROOT / 'docs/serve-openapi-bundle-v1.json').read_bytes())
    for schema in (app, bundle['components']['schemas']['serve-application-v1.schema.json']):
        defs = schema['$defs']
        for key in (app['$defs']['response']['$ref'].split('/')[-1], 'agent_response'):
            response = defs[key]
            data = response['properties']['q4t_audio']['properties']['data']
            assert data['maxLength'] == 32 * 1024 * 1024 and data['pattern'] == '^[A-Za-z0-9+/]+={0,2}$'
            rule, = [r for r in response['allOf'] if r['if'].get('required') == ['q4t_audio']]
            assert rule['then']['properties']['status'] == {'const': 'completed'}
    print('36 cases, 24 rejected, 24 interruption positions, six SDKs, both installed reader sets')


if __name__ == '__main__':
    main()
