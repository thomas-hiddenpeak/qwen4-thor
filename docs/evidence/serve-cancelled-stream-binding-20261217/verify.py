"""Check recorded SDK traffic against both readers and the immutable Thor trace."""
from collections import Counter
from copy import deepcopy
import gzip
import json
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-cancel-recovery-matrix-20261217'
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import cases
from tools.ci.client_handoff import FILES


def load(name, directory=HERE):
    raw = (directory / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def check(records, scenarios, *, before):
    assert set(records) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                            'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    counts = Counter()
    for name, rows in records.items():
        modes = ['sync', 'async'] if name.startswith('python-') else ['node']
        expected = [(mode, case) for mode in modes for case in scenarios]
        for row, (mode, case) in zip(rows, expected, strict=True):
            assert row['mode'] == mode and row['name'] == case['name']
            assert row['sent'] == [['GET', '/v1/responses/' + case['id'], stream, '0'] for stream in (True, False)]
            result = case['expected']
            if before and result == 'invalid' and row['name'] not in ('id', 'model'):
                result = 'cancelled'
            assert row['outcome'] == result, (name, row['name'])
            counts[result] += 1
    assert counts == {'cancelled': 170 if before else 40, 'invalid': 20 if before else 150, 404: 10, 503: 10}


def main():
    if not __debug__:
        raise RuntimeError('Verification needs assertions')
    old, new = load('readback.json', PREVIOUS), load('readback.json')
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert new['files'] == {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}
    assert new['changed'] == [k for k in FILES if new['files'][k] != old['files'][k]] == list(FILES[-2:])
    result, prior = load('results.json.gz'), load('results.json.gz', PREVIOUS)
    assert result['cancel'] == prior['current'] and result['lookup'] == prior['regression']
    assert sum(map(len, result['cancel'].values())) == 260 and sum(map(len, result['lookup'].values())) == 210
    old_tests = result['prior_tests']
    assert 'Ran 4 tests' in old_tests['py'] and 'FAILED (failures=26)' in old_tests['py']
    assert 'fail 4\n' in old_tests['mjs'] and 'pass 0\n' in old_tests['mjs']
    assert 'Ran 200 tests' in result['tests']['py'] and result['tests']['py'].strip().endswith('OK')
    assert all(v in result['tests']['mjs'] for v in ('# pass 192\n', '# fail 0\n', '# skipped 0\n'))
    scenarios = list(cases())
    assert len(scenarios) == len({c['name'] for c in scenarios}) == 21
    check(result['before'], scenarios, before=True)
    check(result['after'], scenarios, before=False)
    for field, value in [('outcome', 'invalid'), ('mode', 'async'), ('name', 'other'),
                         ('sent', []), ('sent', [['GET', '/other', True, '0']])]:
        sample = deepcopy(result['after'])
        sample['python-2.8.1'][0][field] = value
        try:
            check(sample, scenarios, before=False)
        except AssertionError:
            continue
        raise AssertionError('Undetected evidence edit in ' + field)
    print('392 reader tests, 210 comparisons per package, 130 newly rejected mismatches, 470 unchanged cases')


if __name__ == '__main__':
    main()
