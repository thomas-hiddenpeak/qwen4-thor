"""Recheck the original SDK observations and exact page targets without SDKs or network."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from cases import cases, PROOF


def load(name):
    with gzip.open(HERE/(name+'.json.gz')) as src:
        return json.load(src)


def verify():
    plans = cases()
    assert len(plans) == 34
    mixed = json.loads(gzip.decompress((PROOF/'serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
    original = [msg for r in mixed[3:5] for msg in json.loads(r['body'])['data']]
    assert len(original) == 6
    assert plans['short-first']['wire'][1:] == [r['body'] for r in mixed[3:5]]
    assert plans['short-first']['size'] == 4
    for plan in plans.values():
        if len(plan['original']) == 6:
            assert [msg for page in plan['wire'][1:] for msg in json.loads(page)['data']] == original
    checks = load('checks')
    runs = load('results')
    assert set(runs) == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1'}
    assert checks['initial_errors'].keys() == runs.keys()
    for error in checks['initial_errors'].values():
        assert error.strip().endswith('ValueError: stored message page does not match remaining count')
    assert len(checks['commands']) == len(checks['logs']) == 2
    for log, count in [('serve_chat_storage-test_contract',41),('serve_protocol-test_stored_history',20)]:
        output = checks['logs']['check-'+log+'.py.log']
        assert f'Ran {count} tests ' in output and output.rstrip().endswith('OK')
    stops = {name:1 for name in ('stale-detail','missing-detail','wrong-detail','duplicate-tag',
        'wrong-length','wrong-answer-id','cancel-detail','detail-503','extra-response')}
    stops.update({name:2 for name in ('short-first','stale-page','wrong-first','cancel-page')})
    for sdk, readers in runs.items():
        assert set(readers) == {'sync','async'}
        for mode, results in readers.items():
            assert results.keys() == plans.keys()
            counts = Counter(record['outcome'] for record in results.values())
            assert counts == {'mismatch':20,'ok':9,'409':2,'503':1,'cancel':2}
            assert sum(len(record['calls']) for record in results.values()) == 91
            for name, case in plans.items():
                calls = [[['q4t_history_id',case['condition']]] if 'condition' in case else []]
                for i in range(1,stops.get(name,len(case['wire']))):
                    limit = 1 if name == 'shrink' and i > 1 else case['size']
                    query = [['limit',str(limit)],['order','asc'],['q4t_history_id',case['tag']]]
                    if i > 1 and case['statuses'][i-1] == 200:
                        query.insert(0,['after',json.loads(case['wire'][i-1])['last_id']])
                    calls.append(query)
                assert results[name] == dict(calls=calls,outcome=case['outcome']), (sdk,mode,name)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Verification requires the normal interpreter')
    verify()
    print('61 targeted tests and 272 sync/async cases, 728 simulated GETs, no model start')
