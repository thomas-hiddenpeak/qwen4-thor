"""Offline context checks for Responses. No deployment or SDK account required."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
PRIOR = HERE.parent / 'serve-responses-call-limits-20261214'
sys.path.insert(0, str(HERE))
from context import matrix, run, transport
from programs_check import check, originals


def load(name):
    return json.loads((HERE / name).read_bytes())


def main():
    baseline = load('readback.json')
    registered = baseline['registered']
    assert registered == load(PRIOR / 'baseline.json')
    assert baseline['starts'] == baseline['requests'] == 0
    assert load(ISSUED / 'issued.json')['publication']['publication_revision'] == registered['revision'] == 782
    old = load(HERE.parent / 'serve-response-program-binding-20261214/change-validation.json')['inputs']
    packages = load(ISSUED / 'registration/packages.json')
    for role in ('primary', 'fallback'):
        assert registered['packages'][role] == packages[role]['manifest_sha256']
        for suffix in ('py', 'mjs'):
            path = 'tools/serve_responses/stream_client.' + suffix
            assert baseline['original'][path] == old[path] != sha256((ROOT / path).read_bytes()).hexdigest()
            assert registered['files'][path] == packages[role]['client_files'][path]
    rows = matrix()
    expected = {key: row['valid'] for key, row in rows.items()}
    assert len(rows) == 70 and sum(expected.values()) == 18
    assert load('before.json') == dict.fromkeys(rows, True)
    for base in ('tls-nullable', 'mixed'):
        for mode in ('json', 'stream', 'suffix', 'lookup'):
            prefix = base + '-' + mode + '-'
            reference = rows[prefix+'original']
            assert reference['valid'] and reference['resource']['model'] == reference['request']['model']
            for name in ['no-model', 'wrong-model'] + (
                    ['parent', 'orphan', 'extra-conversation'] if base == 'tls-nullable'
                    else ['id-swap', 'id-missing', 'object-swap', 'object-missing', 'unexpected-parent']):
                bad = rows[prefix+name]
                assert not bad['valid'] and bad['resource']['id'] == reference['resource']['id']
                assert bad['resource']['output'] == reference['resource']['output']
    assert run(ROOT / 'tools/serve_responses', 'after') == load('after.json') == expected
    assert {k: v['valid'] for k, v in transport().items()} == expected
    sdk = load('sdk.json')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                        'node-6.34.0', 'node-7.47.0'}
    assert all(v == expected for v in sdk.values())
    original = originals()
    assert original['function-answer']['request']['previous_response_id'] == original['function']['resource']['id']
    assert original['custom-answer']['request']['conversation'] == original['custom-get']['resource']['conversation']['id']
    valid = dict.fromkeys(original, True)
    assert check(ROOT / 'tools/serve_responses') == load('programs.json') == valid
    assert load('program-sdks.json') == dict.fromkeys(sdk, valid)
    print('70 context cases and nine program records. 27 accepted, 52 rejected. Six SDK records agree.')


if __name__ == '__main__':
    main()
