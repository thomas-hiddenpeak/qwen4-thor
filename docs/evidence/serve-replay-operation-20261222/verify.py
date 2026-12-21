"""Check the local rejection point, every SDK transport and both delivery channels."""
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


def load(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def verify():
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    prior = load(HERE.parent/'serve-replay-accounting-20261222/readback.json')
    pack = load(HERE/'readback.json')
    assert pack['previous_archive_sha256'] == prior['final_archive_sha256']
    assert pack['final_archive_sha256'] == 'a63a965ba27db143882a2e01e03fc6225443438a89393d9ee97abf851d2d3768'
    assert len(FILES) == 8 and pack['files'] == {
        f: hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in FILES}
    assert [f for f in FILES if pack['files'][f] != prior['files'][f]] == pack['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    cases = rows()
    assert len(cases) == 96
    named = {'python-3.42.1', 'python-3.55.1', 'node-7.47.0'}
    for version in ('old', 'new'):
        runs = load(HERE/(version+'.json.gz'))
        assert runs == load(HERE/(version+'-source.json.gz'))
        assert set(runs) == named | {'node-6.34.0', 'python-2.8.1', 'python-2.33.0'}
        counts = Counter()
        for sdk, modes in runs.items():
            assert set(modes) == ({'node'} if sdk.startswith('node-') else {'sync', 'asynchronous'})
            for series in modes.values():
                assert series.keys() == cases.keys()
                for key, row in cases.items():
                    first, replay, trace = series[key]
                    lookup, beta = row['mode'] == 'lookup', row['beta']
                    expected = [False, 1] if lookup else [True, row['after'] + 1]
                    assert first == [[True, False] if lookup else [True], 'delivered', *expected]
                    assert replay[2:] == expected
                    local = not row['valid'] and not row['remote']
                    blocked = local and version == 'new'
                    query = {'stream': 'true'}
                    if beta:
                        query['beta'] = 'true'
                    style = 'resource' if not beta or sdk in named else 'resource_query'
                    get = ['GET', '/v1/responses/' + row['rid'], query, '0', style]
                    assert trace == ([] if blocked else [get]), (key, sdk)
                    assert replay[0] == ([] if blocked else [True])
                    delivered = not blocked and not row['remote']
                    field = 'metadata' if key.split('/')[-1].startswith(('metadata', 'labels')) else 'flag'
                    assert replay[1] == ('delivered' if delivered else
                                         f'Response {field} differs from original operation'), (key, sdk)
                    counts[row['valid'], delivered, len(trace)] += 1
        assert counts == {(True, True, 1): 160, (False, False, 1): 120,
                          (False, version == 'old', int(version == 'old')): 680}
    previous = load(HERE.parent/'serve-stored-tool-order-20261221/indexed.json.gz')
    assert load(HERE/'indexed.json.gz') == previous
    assert sum(len(s) for r in previous.values() for s in r.values()) == 160
    tests = load(HERE/'tests.json.gz')
    assert 'Ran 409 tests' in tests['python'] and tests['python'].strip().endswith('OK')
    for count in ('pass 398', 'fail 0', 'cancelled 0', 'skipped 0', 'todo 0'):
        assert any(line in ('ℹ '+count, '# '+count) for line in tests['node'].splitlines())
    print('960 pairs per channel, 160 preserved, 680 stopped before GET and 120 on GET, 160 controls, 807 tests')


if __name__ == '__main__':
    verify()
