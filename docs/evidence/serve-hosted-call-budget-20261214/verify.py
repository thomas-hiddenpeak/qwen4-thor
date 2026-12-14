"""Verify the selected offline contracts with local readers and pinned wire records."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
PRIOR = HERE.parent / 'serve-assistant-stream-binding-20261214'
sys.path.insert(0, str(HERE))
import mixed
import regression


def load(name):
    return json.loads((HERE / name).read_bytes())


def main():
    record = load('readback.json')
    registered = record['registered']
    assert registered == load(regression.CONTEXT / 'readback.json')['registered']
    assert record['starts'] == record['requests'] == 0
    issued = load(ISSUED / 'issued.json')['publication']
    assert issued['publication_revision'] == registered['revision'] == 782
    old = load(PRIOR / 'change-validation.json')['inputs']
    packages = load(ISSUED / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        assert registered['packages'][role] == packages[role]['manifest_sha256']
        for suffix in ('py', 'mjs'):
            path = 'tools/serve_responses/stream_client.' + suffix
            assert record['original'][path] == old[path] != sha256((ROOT / path).read_bytes()).hexdigest()
            assert registered['files'][path] == packages[role]['client_files'][path]

    rows = mixed.matrix()
    original = mixed.originals()
    assert len(original) == 18 and all(rows[k] == row and row['valid'] for k, row in original.items())
    assert sum(bool(r['events']) for r in original.values()) == 8
    assert sum(len(r['events']) for r in original.values()) == 416
    expected = {k: row['valid'] for k, row in rows.items()}
    assert len(rows) == 106 and sum(expected.values()) == 30
    assert load('before.json') == load('installed.json') == dict.fromkeys(rows, True)
    for tool in ('web', 'approval', 'approved', 'denied', 'python'):
        low, high = rows['mixed-' + tool], rows['allowed-' + tool]
        assert low['resource'] == high['resource']
        assert low['request']['max_tool_calls'] == 1 and not low['valid']
        assert high['request']['max_tool_calls'] == 2 and high['valid']
    for base in ('python-initial', 'python-resume', 'shell-live', 'shell-resumed'):
        assert rows[base + '-limited']['resource'] == original[base]['resource']
        assert not rows[base + '-limited']['valid']
    client = ROOT / 'tools/serve_responses'
    assert mixed.run('after', client) == load('after.json') == expected
    sdk = load('sdk.json')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                        'node-6.34.0', 'node-7.47.0'}
    assert all(actual == expected for actual in sdk.values())
    assert regression.run(client) == load('regression.json')
    print('106 hosted cases including 18 recordings, 416 stream cuts and 76 refusals. '
          'Six SDK receipts agree. 70 context and 80 program checks passed.')


if __name__ == '__main__':
    main()
