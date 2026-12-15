"""Verify the registered pair, the replay conditions, and every SDK cursor and outcome."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from replay import PREVIOUS, VERSIONS, cases


def read(path):
    return json.loads(path.read_bytes())


def main():
    registered = PREVIOUS['REGISTERED']
    packages = read(registered / 'packages.json')
    publication = read(registered.parent / 'issued.json')['publication']
    plan = read(HERE / 'plan.json')
    assert publication['publication_revision'] == plan['publication_revision'] == 784
    assert plan['format'] == 'q4t-incremental-distribution-v2'
    assert set(plan['roles']) == {'primary', 'fallback'}
    previous = read(Path(PREVIOUS['HERE']) / 'tool-current.json')
    bundled, before, current, usage = [read(HERE / (name + '.json'))
                                       for name in ('bundled', 'before', 'current', 'usage')]
    assert before['readers'] == previous['readers']
    assert usage['readers'] == current['readers']
    assert usage['input_sha256'] == previous['input_sha256'] == sha256(
        json.dumps(PREVIOUS['dispatch_cases']()).encode()).hexdigest()
    assert usage['results'] == previous['results'] and set(usage['results']) == VERSIONS
    assert all(len(rows) == 44 for rows in usage['results'].values())
    assert set(current['readers']) == set(bundled['readers']) == {'stream_client.py', 'stream_client.mjs'}
    for role, item in plan['roles'].items():
        assert item['manifest'] == publication[role] == packages[role]['manifest_sha256']
        assert len(item['files']) == 203 and len(item['changes']) == 2
        for name, pin in current['readers'].items():
            path = 'tools/serve_responses/' + name
            member = 'engine/clients/' + path
            assert item['changes'][member] == packages[role]['client_files'][path] == bundled['readers'][name]
            assert item['files'][member] == sha256((ROOT / path).read_bytes()).hexdigest() == pin
            assert len({pin, before['readers'][name], bundled['readers'][name]}) == 3

    inputs = cases()
    digest = sha256(json.dumps(inputs).encode()).hexdigest()
    assert len(inputs) == 120 and sum(r['valid'] for r in inputs.values()) == 20
    for matrix in (bundled, before, current):
        assert matrix['input_sha256'] == digest and set(matrix['results']) == VERSIONS
        for results in matrix['results'].values():
            assert results.keys() == inputs.keys()
            for name, row in inputs.items():
                role, channel, variant = name.split('/')
                assert role in plan['roles']
                declaration = row['request']['tools'][1]['tools'][0]
                params = declaration['parameters']
                assert declaration['strict'] and declaration['name'] == 'read_project_record'
                assert {k: v['const'] for k, v in params['properties'].items()} == {
                    'path': 'docs/MODEL.md', 'start_line': 1, 'line_count': 3}
                assert params['additionalProperties'] is False and len(params['required']) == 3
                assert row['valid'] == (variant in ('original', 'equivalent'))
                valid = row['valid'] or matrix is not current
                accepted, refused = {'create': (None, None), 'get': (None, None), 'sse': (6, 0),
                                     'recover': (0, 0), 'suffix': (6, 5)}[channel]
                assert results[name] == [valid, accepted if valid else refused], (name, results[name])
    python = (HERE / 'python.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in python) == 88 and python[-1] == 'OK'
    node = (HERE / 'node.log').read_text().splitlines()
    assert all('ℹ ' + name in node for name in ('pass 83', 'fail 0', 'skipped 0'))
    print('Verified 120 function argument cases and 44 historical outcomes per SDK across six SDK versions.')


if __name__ == '__main__':
    main()
