"""Recheck the exact archive, both installed identities, and current readers offline."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import ROOT, ARCHIVE, NAMES, cases
from reader import read
from sdk import fixtures


def load(name):
    return json.loads((HERE / (name + '.json')).read_bytes())


def main():
    archive = json.loads((ARCHIVE / 'decision.json').read_bytes())
    assert archive['status'] == 'PASS_RESPONSES_MODERATION_TARGETED_BUSINESS'
    assert archive['actual_tool_executions'] == 1
    rows = cases()
    assert sum(len(rows[name]['events']) for name in NAMES) == 342
    assert len({rows[name]['wire_sha256'] for name in NAMES}) == len(NAMES) == 9
    expected = {k: r['valid'] for k, r in rows.items()}
    before = load('before')
    assert before['readers'] == ['sync', 'async', 'node']
    assert before['verdicts'] == dict.fromkeys(expected, True)
    assert len(expected) == 39 and sum(expected.values()) == 12
    packages = load('../serve-observer-mov-release-20261213/registration/packages')
    assert set(before['installed']) == {'primary', 'fallback'}
    for key, value in before['installed'].items():
        assert value['manifest'] == packages[key]['manifest_sha256']
        assert len(value['files']) == 3
        for name, digest in value['files'].items():
            assert name.startswith('tools/serve_responses/stream_client.')
            assert packages[key]['client_files'][name] == digest
    assert read(ROOT / 'tools/serve_responses', True) == expected == load('after')
    sdk = load('sdk')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                        'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    selected = {k: r['valid'] for k, r in fixtures().items()}
    assert len(selected) == 12 and sum(selected.values()) == 9
    assert all(value == selected for value in sdk.values())
    assert load('types') == {'compiler': 'Version 5.9.3', 'node-6.34.0': 0, 'node-7.47.0': 0}

    old, new = load('schema-before'), load('schema-after')
    assert len(new) == len(old) == 6
    for key in ('response', 'response_event'):
        for source in (old, new):
            assert source[key] == source['post_' + key] == source['get_' + key]
        assert len(old[key]) == 5
        assert len(new[key]) == (14 if key == 'response' else 13)
        assert set(old[key]) < set(new[key]) <= {k for k, v in expected.items() if not v}
        assert {'missing-usage', 'missing-reports', 'missing-score', 'filtered-tool'} <= set(new[key])
    # Check the public selection even on hosts without jsonschema or either SDK.
    docs = ROOT / 'docs'
    app = json.loads((docs / 'serve-application-v1.schema.json').read_bytes())
    bundle = json.loads((docs / 'serve-openapi-bundle-v1.json').read_bytes())
    defs = app['$defs']
    embedded = bundle['components']['schemas']['serve-application-v1.schema.json']['$defs']
    response = defs['response']['$ref'].split('/')[-1]
    for key in (response, 'agent_response'):
        for source in (defs, embedded):
            definition = source[key]
            review = definition['properties']['moderation']['anyOf'][0]
            assert review['required'] == ['input', 'output']
            assert all(p['$ref'].endswith('/response_moderation_report')
                       for p in review['properties'].values())
            assert any(rule.get('then', {}).get('required') == ['q4t_moderation_usage']
                       for rule in definition['allOf'])
    print('39 cases, 27 rejected by all readers, two interruption paths, six SDK results, two installed identities')


if __name__ == '__main__':
    main()
