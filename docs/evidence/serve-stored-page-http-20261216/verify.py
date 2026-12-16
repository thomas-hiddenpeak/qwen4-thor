"""Reconcile the four SDK replays with the earlier native pagination evidence."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-stored-page-identity-20261216'
SDK = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}


def read(folder):
    return json.loads(gzip.decompress((folder/'observations.json.gz').read_bytes()))


def verify():
    before = read(PRIOR)
    now = read(HERE)
    for script in ('sdk.py', 'fixtures.py'):
        assert (HERE/script).read_bytes() == (PRIOR/script).read_bytes()
    assert (HERE/'base.txt').read_text().strip() == '1290cd1a13f8e66ebe7b43af278e0ca0f3f5ece9'
    prior_inputs = json.loads((PRIOR/'change-validation.json').read_bytes())['inputs']
    for path, digest in now['base_sources'].items():
        assert prior_inputs[path] == digest
    valid = {'mixed-first', 'mixed-last', 'uppercase', 'citation', 'pair'}
    valid.update(f'native-{i}' for i in range(5))
    refused = dict.fromkeys(('accepted','partial','range','missing-type','html','two-types'), 'ValueError')
    refused.update(fraction='ValidationError', underflow='ValidationError',
                   utf16='UnicodeDecodeError', unpaired='UnicodeEncodeError')
    assert len(valid)==len(refused)==10
    for stage in ('before','after','regression','regression-counted'):
        assert set(now[stage]) == SDK
        for label, record in now[stage].items():
            assert label == 'python-' + record['version']
            decisions = record['decisions']
            assert record["gets"] == len(decisions)
            if stage in ('before','after'):
                expected = dict.fromkeys(valid, True)
                expected.update(refused if stage=='after' else dict.fromkeys(refused, True))
                assert decisions == dict(expected, unknown=404)
                assert record['gets']==21
                continue
            old = before['after' if stage=='regression' else 'counted'][label]
            assert record['gets']==old['gets']==(29 if stage=='regression' else 9)
            expected = old['decisions'].copy()
            if stage=='regression':
                for k in ('duplicate-field','duplicate-payload'):
                    assert expected[k].startswith('duplicate field')
                    expected[k]='duplicate JSON key'
            assert decisions == expected
    for name, count in [('test_contract.py.log',12),('test_stored_history.py.log',13),
                        ('history-20.log',20)]:
        log=now['logs'][name]
        assert f'Ran {count} tests' in log and log.endswith('\nOK\n')
        assert 'skipped' not in log and 'FAILED' not in log
    print('PASS 45 contracts, 84 prior GETs, 84 updated GETs, 152 pagination regressions.')


if __name__ == '__main__':
    verify()
