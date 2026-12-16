"""Read only the captured SDK calls. Never send a cancellation or run a model."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent / 'serve-stored-response-read-20261217'
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import cases, checked
from tools.ci.client_handoff import FILES


def load(name, directory=HERE):
    raw = (directory / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def check(records, scenarios, control):
    assert set(records) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                            'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    counts = Counter()
    for name, rows in records.items():
        modes = ['sync', 'async'] if name.startswith('python-') else ['node']
        expected = [(mode, case) for mode in modes for case in scenarios]
        for row, (mode, case) in zip(rows, expected, strict=True):
            assert row['mode'] == mode and row['name'] == case['name']
            counts[row['outcome']] += 1
            if control:
                assert row['outcome'] == case['outcome']
                retry = [['POST', '1']] if case['name'].endswith('-stripped') else []
                assert row['sent'] == [['POST', '0'], *retry, ['GET', '0']]
            else:
                assert row['outcome'] == case['expected']
                assert row['sent'] == [['POST', '/v1/responses/' + case['id'] + '/cancel', '0',
                                         case['selector']]]
    if control:
        assert counts == {'completed': 30, 'cancelled': 30}
    else:
        assert counts == {'completed': 20, 'cancelled': 20, 'queued': 20, 'invalid': 120,
                          'lost': 20, 503: 40, 404: 20}


def main():
    if not __debug__:
        raise RuntimeError('Verification needs assertions')
    result = load('results.json.gz')
    old, new = load('readback.json', OLD), load('readback.json')
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert new['files'] == {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}
    assert new['changed'] == [k for k in FILES if new['files'][k] != old['files'][k]] == list(FILES[5:])
    assert result['regression'] == load('results.json.gz', OLD)['current']
    assert sum(map(len, result['regression'].values())) == 210
    assert 'Ran 195 tests' in result['tests']['py'] and result['tests']['py'].strip().endswith('OK')
    assert all(v in result['tests']['mjs'] for v in ('# pass 187\n', '# fail 0\n', '# skipped 0\n'))
    assert [s.split() for s in result['types'].splitlines()] == [
        ['Version', '5.9.3'], ['node-6.34.0', '0'], ['node-7.47.0', '0']]
    check(result['recorded'], cases(), True)
    scenarios = checked()
    check(result['current'], scenarios, False)
    for key, value in [('outcome', 'cancelled'), ('mode', 'async'),
                       ('sent', [['POST', '/v1/responses', '0', False]]),
                       ('sent', []), ('sent', [['GET', '0']])]:
        bad = deepcopy(result['current'])
        bad['python-3.55.1'][0][key] = value
        try:
            check(bad, scenarios, False)
        except AssertionError:
            continue
        raise AssertionError('modified row accepted')
    for extra in (['POST', '1'], ['GET', '0']):
        bad = deepcopy(result['current'])
        bad['node-7.47.0'][4]['sent'].append(extra)
        try:
            check(bad, scenarios, False)
        except AssertionError:
            continue
        raise AssertionError('unexpected request accepted')
    print('PASS 260 one-shot cancellations, 60 SDK controls, 210 unchanged reads, '
          '382 unit tests, 2 TS checks, 7 modified rows rejected')


if __name__ == '__main__':
    main()
