"""Check client identities, recorded SDK decisions and exact recovery positions offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from matrix import matrix, PRIOR
from selection import selection


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def clients(records):
    package = read(HERE/'readback.json')
    parent = read(PRIOR/'readback.json')
    assert package['previous_archive_sha256'] == parent['final_archive_sha256']
    assert len(package['files']) == 8 and set(package['files']) == set(parent['files'])
    assert set(package['changed']) == {'tools/serve_responses/stream_client.' + ext for ext in ('py','mjs')}
    for name, value in package['files'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest() == value
        assert (value != parent['files'][name]) == (name in package['changed'])
    for stage, identity in [('before',parent),('current',package)]:
        assert records[stage]['readers'] == {Path(k).name:v for k,v in identity['files'].items()
                                             if k.startswith('tools/serve_responses/stream_client.')}
    logs = records['tests']
    assert 'web_search-web_search' in logs['selection-initial.log']
    for name in ('parameters_are_pinned_before_the_first_fragment',
                 'tool_choice_is_snapshotted_before_advancing_the_stream'):
        assert 'ERROR: test_'+name in logs['check-01.py.log']
    assert 'ERROR: test_lookup_freezes_decisions' in logs['check-02.py.log']
    assert '# fail 2' in logs['check-01.mjs.log'] and '# fail 1' in logs['check-02.mjs.log']
    assert logs['check-03.py.log'].count(' ... ok\n') == 165 and logs['check-03.py.log'].rstrip().endswith('OK')
    assert {'# pass 156','# fail 0','# skipped 0','# cancelled 0'} <= set(logs['check-03.mjs.log'].splitlines())


def replay(records):
    sdks = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    rows = matrix()
    expected = {k:[r['valid'],r['checkpoint']] for k,r in rows.items()}
    assert len(rows) == 53 and sum(r['valid'] for r in rows.values()) == 6
    assert sum(1 + int(r['mode'] in ('lookup','resume')) for r in rows.values()) == 73
    assert expected['resume-release-direct'] == [False,1]
    assert expected['resume-order'] == expected['resume-same'] == [True,17]
    for key, row in rows.items():
        if key.startswith('progress-'):
            assert expected[key] == [False,None if key.startswith('progress-0-') else 0]
        if key.startswith('suffix-') and not row['valid']:
            assert row['checkpoint'] == 16
    controls = selection()
    outcomes = {k:r['valid'] for k,r in controls.items()}
    assert len(outcomes) == 75 and sum(outcomes.values()) == 33
    assert sum(1 + int(bool(r['lookup'])) for r in controls.values()) == 79
    baseline = read(PRIOR/'checks.json.gz')['sdk']['current']
    for dataset in (records['before']['results'], records['current']['results'], records['selection']):
        assert set(dataset) == sdks
    for sdk in sdks:
        before = records['before']['results'][sdk]
        assert before.keys() == expected.keys() and all(result[0] for result in before.values())
        assert before['resume-release-direct'] == [True,8]
        assert records['current']['results'][sdk] == expected
        assert records['selection'][sdk] == outcomes
        assert {k:outcomes[k] for k in baseline[sdk]} == baseline[sdk]
        assert not any(outcomes[k] for k in ('original-unprojected','wrong-optional','wrong-wide'))


if __name__ == '__main__':
    data = read(HERE/'observations.json.gz')
    clients(data)
    replay(data)
    print('PASS 321 unit tests, 36 valid reads, 282 blocked, 432 prior decisions and 18 projection checks.')
