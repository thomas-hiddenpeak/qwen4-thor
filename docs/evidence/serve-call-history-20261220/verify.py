"""Verify every history outcome, cursor and SDK transport from both packages."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CASES = runpy.run_path(str(HERE/'cases.py'))
PRIOR = CASES['PRIOR']


def main():
    assert __debug__
    old = json.loads((PRIOR/'readback.json').read_bytes())
    new = json.loads((HERE/'readback.json').read_bytes())
    assert new['previous_archive_sha256'] == old['final_archive_sha256']
    assert new['files'].keys() == old['files'].keys() and len(old['files']) == 8
    changes = sorted(k for k, value in new['files'].items() if old['files'][k] != value)
    assert changes == new['changed'] == ['tools/serve_responses/stream_client.'+ext for ext in ('mjs','py')]
    for name, value in new['files'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest() == value, name
    logs = json.loads((HERE/'unit.json').read_bytes())
    assert 'Ran 285 tests' in logs['python'] and logs['python'].endswith('OK\n')
    assert '# pass 279\n# fail 0' in logs['node']
    assert 'receipt_shapes' in logs['sandbox_import']
    assert 'review/LICENSE' in logs['review_extract']
    first = json.loads((HERE/'review-package.json').read_bytes())
    assert first['final_archive_sha256'] == '35fd6d35cce4e2f18cf7a679ec3656209c2cdb31774da29dcc2de19d1339dbf9'
    assert first['previous_archive_sha256'] == old['final_archive_sha256']
    assert first['changed'] == changes
    actual = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    regression = json.loads(gzip.decompress((PRIOR/'observations.json.gz').read_bytes()))['new']
    assert actual['regression'] == regression
    assert sum(len(rows) for sessions in regression.values() for rows in sessions.values()) == 6400
    cases = CASES['cases']()
    assert len(cases) == 434 and sum(row['beta'] for row in cases.values()) == 217
    assert sum(row['mode'].startswith('key-') for row in cases.values()) == 146
    for version, field in [('old','before'), ('review','before'), ('new','expected')]:
        subset = {k:v for k,v in cases.items() if v.get('mutate') or k.startswith('local/')}
        selected = subset if version == 'review' else cases
        assert set(actual[version]) == set(CASES['BASE']['TAGS'])
        counts = Counter()
        for tag, sessions in actual[version].items():
            assert set(sessions) == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
            for api, results in sessions.items():
                assert results.keys() == selected.keys()
                for key, case in selected.items():
                    mode, state = case['mode'], case[field]
                    if version == 'review' and case.get('mutate') and not mode.startswith('key-'):
                        state = 'rejected'
                    reads = [True,False] if mode == 'lookup' else [mode not in ('get','key-json')]
                    done = mode in ('stream','numeric') and state != 'rejected'
                    last = case['after'] if mode not in ('lookup','stream') else 1
                    expected = [reads,state,done,case['last'] if done else last]
                    assert results[key] == expected, (version,tag,api,key,results[key],expected)
                    if version == 'new' and state != 'rejected':
                        assert results[key] == actual['old'][tag][api][key]
                    counts[state] += 1
        assert counts == {
            'old': Counter(tool=3280, both=480, completed=480, answer=100),
            'review': Counter(tool=160, rejected=240, completed=480),
            'new': Counter(tool=960, both=240, completed=240, answer=100, rejected=2800),
        }[version]
    print('History: 4340 paired cases, 2800 repeat actions blocked, 100 recorded answer reads, '
          '880 review probes, 6400 regressions.')


if __name__ == '__main__':
    main()
