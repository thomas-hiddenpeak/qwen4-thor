"""Read the native and SDK comparison without network, model or SDK access."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import matrix
import responses_cases


def read(name):
    p = HERE / name
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix == '.gz' else data)


def package():
    new = read('readback.json')
    prior = read(HERE.parent / 'serve-chat-tool-identity-20261216/readback.json')
    assert new['previous_archive_sha256'] == prior['final_archive_sha256'] != new['final_archive_sha256']
    assert new['live_tool_requests'] == new['model_starts'] == 0
    assert new['files'].keys() == prior['files'].keys() and len(new['files']) == 8
    changed = {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs',
               'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    for name, digest in new['files'].items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == digest
        assert (name in changed) == (digest != prior['files'][name])
    issued = read(HERE.parent / 'serve-responses-group-20261215/registration/packages.json')
    assert issued.keys() == new['packages'].keys() == {'primary', 'fallback'}
    for role, observed in new['packages'].items():
        assert observed['manifest_sha256'] == issued[role]['manifest_sha256']
        assert observed['client_files'].keys() == changed
        for name, digest in observed['client_files'].items():
            assert issued[role]['client_files'][name] == digest != new['files'][name]


def chat():
    before, after = read('before.json'), read('after.json')
    names = [case['case'] for case in matrix.scenarios()]
    assert len(names) == len(set(names)) == 84
    assert names == before['cases'] == after['cases']
    assert before['native'] == after['native']
    accepted = {'https', 'mailto', 'custom', 'scheme', 'limit', 'ascii-limit'}
    expected = [name.rsplit('-', 2)[0] in accepted for name in names]
    assert Counter(expected) == {True: 24, False: 60}
    assert after['native'] == [('ok' if ok else 'messages[0].annotations[0].url_citation.url') for ok in expected]
    for key in ('python', 'node-6.34.0', 'node-7.47.0'):
        assert before[key] == [True] * 84 and after[key] == expected


def responses():
    logs = read('responses.json.gz')
    source = (HERE / 'responses_cases.py').read_text()
    prior = source.replace("            if mode in ('sse', 'json'):\n                resource['model'] = request['model']\n", '')
    assert sha256(prior.encode()).hexdigest() == read('readback.json')['first_fixture_sha256']
    scenarios = responses_cases.scenarios()
    assert len(scenarios) == 34
    assert set(logs['sdk-final']) == {'node-6.34.0', 'node-7.47.0', 'python-2.8.1',
                                     'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
    counts = Counter()
    for sdk, rows in logs['sdk-final'].items():
        prefixes = ('sync-', 'async-') if sdk.startswith('python') else ('',)
        wanted = {prefix + k: v for prefix in prefixes for k, v in scenarios.items()}
        initial, repeat = logs['sdk'][sdk], logs['sdk-repeat'][sdk]
        assert rows.keys() == initial.keys() == wanted.keys()
        assert repeat.keys() == {k for k, v in wanted.items() if v['mode'] in ('json', 'sse')}
        assert all(not initial[k]['ok'] for k in repeat)
        assert rows == initial | repeat
        for name, row in rows.items():
            mode = wanted[name]['mode']
            ok = name.endswith(('-ok', '-limit'))
            assert row['ok'] is ok
            counts[ok] += 1
            if mode == 'lookup':
                invalid_uri = name.endswith(('-relative', '-control', '-over', '-invalid-scheme'))
                assert row['calls'] == (['POST'] if invalid_uri else ['POST', 'GET'])
                assert row['position'] == 3
            elif mode == 'sse':
                assert row['calls'] == ['POST'] and row['position'] == (8 if ok else 0)
            else:
                assert row['calls'] == ['GET'] and row['position'] is None
    assert counts == {True: 80, False: 260}


def contracts():
    logs = read('tests.json.gz')
    assert 'TOOLS_PENDING' in logs['before-py'] and 'TOOLS_PENDING' in logs['initial-history']
    assert 'fail 3' in logs['red-js'] and 'Response context differs' in logs['debug']
    assert 'AssertionError' in logs['focus-py'] and 'Missing expected exception' in logs['focus-js']
    for name, count in [('recovery2', 44), ('py', 103), ('bridge', 16), ('receipts', 23), ('responses-py', 135)]:
        assert f'Ran {count} tests' in logs[name] and logs[name].strip().endswith('OK')
    for name, count in [('node-7.47.0', 112), ('responses-js', 128)]:
        assert all(token in logs[name] for token in (f'# pass {count}', '# fail 0', '# skipped 0'))


if __name__ == '__main__':
    package()
    chat()
    responses()
    contracts()
    print('Verified 561 contracts, 252 Chat comparisons, 340 Responses reads, no live service changes.')
