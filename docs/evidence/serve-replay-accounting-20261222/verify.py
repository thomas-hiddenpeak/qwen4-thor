"""Check the two channels, every transport, and the raw terminal projection."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from fixtures import rows
from tools.ci.client_handoff import FILES
from tools.serve_responses import stream_client as reader


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def verify():
    prior = load(HERE.parent/'serve-replay-diagnostics-20261222/readback.json')
    pack = load(HERE/'readback.json')
    assert pack['previous_archive_sha256'] == prior['final_archive_sha256']
    assert pack['final_archive_sha256'] == 'cd229240b2156ae22311f760b91a6dd924ce3d46fec1c0d1d6fc68333b9ac3f9'
    assert len(FILES) == 8 and pack['files'] == {
        f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in FILES}
    assert [f for f in FILES if pack['files'][f] != prior['files'][f]] == pack['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    matrix = rows()
    assert len(matrix) == 208 and sum(row['valid'] for row in matrix.values()) == 72
    for key, row in matrix.items():
        initial = json.loads(row['saved'])
        final = [json.loads(s[5:]) for s in row['full'].splitlines() if s.startswith('data:')][-1]
        rid = row['rid']
        assert initial['id'] == final['response']['id'] == rid
        assert (reader._replay_signature(initial, rid) ==
                reader._replay_signature(final['response'], rid)) == row['valid'], key

    named = {'python-3.42.1', 'python-3.55.1', 'node-7.47.0'}
    sdks = named | {'node-6.34.0', 'python-2.8.1', 'python-2.33.0'}
    for version in ('old', 'new'):
        runs = load(HERE/(version+'.json.gz'))
        assert runs == load(HERE/(version+'-source.json.gz'))
        assert set(runs) == sdks
        counts = Counter()
        for sdk, modes in runs.items():
            assert set(modes) == ({'node'} if sdk.startswith('node-') else {'sync', 'asynchronous'})
            for series in modes.values():
                assert series.keys() == matrix.keys()
                for key, row in matrix.items():
                    prior, replay, trace = series[key]
                    lookup, beta = row['mode'] == 'lookup', row['beta']
                    expected = [False, 1] if lookup else [True, row['after'] + 1]
                    assert prior == [[True, False] if lookup else [True], 'delivered', *expected]
                    assert replay[0] == [True] and replay[2:] == expected
                    query = {'stream': 'true'}
                    if beta:
                        query['beta'] = 'true'
                    style = 'resource' if not beta or sdk in named else 'resource_query'
                    assert trace == [['GET', '/v1/responses/' + row['rid'], query, '0', style]]
                    if version == 'old' and key.endswith('/top_logprobs'):
                        assert replay[1] == 'Response top_logprobs differs from request'
                    else:
                        assert replay[1] in ('delivered', 'Replay differs from observed terminal')
                    delivered = replay[1] == 'delivered'
                    counts[row['valid'], delivered] += 1
                    if version == 'new':
                        assert delivered == row['valid'], (key, sdk)
        assert (counts[True, True], counts[False, False], counts[False, True], counts[True, False]) == {
            'old': (720, 440, 920, 0), 'new': (720, 1360, 0, 0)}[version]
    # Preserve the prior release's full diagnostics comparison on every SDK.
    diagnostics = load(HERE.parent/'serve-replay-diagnostics-20261222/new.json.gz')
    checked = 0
    for sdk, modes in diagnostics.items():
        for mode, series in modes.items():
            for key, value in series.items():
                assert runs[sdk][mode][key] == value
                checked += 1
    assert checked == 800
    previous = load(HERE.parent/'serve-stored-tool-order-20261221/indexed.json.gz')
    assert load(HERE/'indexed.json.gz') == previous
    assert sum(len(s) for r in previous.values() for s in r.values()) == 160
    tests = load(HERE/'tests.json.gz')
    assert 'Ran 408 tests' in tests['python'] and tests['python'].strip().endswith('OK')
    assert '# pass 397\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' in tests['node']
    print('2080 replays per channel, 720 preserved and 1360 rejected, 160 indexed controls, 805 tests')


if __name__ == '__main__':
    verify()
