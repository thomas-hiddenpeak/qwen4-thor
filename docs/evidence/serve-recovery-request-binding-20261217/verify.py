"""Validate the old and current SDK observations without loading an SDK."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-responses-receipt-client-20261217'
sys.path[:0] = [str(HERE), str(ROOT)]
from binding import binding
from tools.ci.client_handoff import FILES


def read(path):
    return json.loads(path.read_bytes())


def verify():
    assert __debug__
    before = read(HERE/'before.json')
    assert before['accepted_id'] != before['wanted_id']
    assert before['wanted_background'] is True and before['received_background'] is False
    assert before['wrong_metadata'] == 'queued'
    result = json.loads(gzip.decompress((HERE/'results.json.gz').read_bytes()))
    old = read(PREVIOUS/'readback.json')
    new = read(HERE/'readback.json')
    assert result['old']['archive'] == old['final_archive_sha256'] == new['previous_archive_sha256']
    assert result['current']['archive'] == new['final_archive_sha256'] != new['previous_archive_sha256']
    assert new['files'] == {name: sha256((ROOT/name).read_bytes()).hexdigest() for name in FILES}
    assert new['changed'] == [f for f in FILES if old['files'][f] != new['files'][f]] == list(FILES[6:])
    controls = read(PREVIOUS/'results.json')
    assert len(controls) == 6 and sum(map(len, controls.values())) == 140
    for tag, prior in [('old', True), ('current', False)]:
        actual = result[tag]['results']
        cases = binding(prior)
        assert set(controls) == set(actual)
        assert len(cases['rows']) == len({r['name'] for r in cases['rows']}) == (21 if prior else 35)
        assert cases['ids']['background'] == before['wanted_id']
        assert cases['ids']['sse'] == before['accepted_id']
        for sdk, rows in actual.items():
            modes = [False, True] if sdk.startswith('python-') else [True]
            assert rows == [dict(name=r['name'], asynchronous=mode, outcome=r['outcome'],
                                 requests=[['POST', '0', '/v1/responses']])
                            for mode in modes for r in cases['rows']]
    good = refused = 0
    for sdk, previous in controls.items():
        names = {r['name'] for r in previous}
        rows = result['current']['results'][sdk]
        assert [r for r in rows if r['name'] in names] == previous
        changes = [r for r in rows if r['name'] not in names]
        for a, b in zip(result['old']['results'][sdk], changes, strict=True):
            assert a['outcome'] in ('completed', 'queued', 'in_progress')
            if a == b:
                good += 1
            else:
                assert dict(a, outcome='invalid') == b
                refused += 1
    assert (good, refused) == (40, 170)
    tests = result['tests']
    assert 'Ran 191 tests' in tests['py'] and tests['py'].strip().endswith('OK')
    assert all('# '+line+'\n' in tests['mjs'] for line in ('pass 183', 'fail 0', 'skipped 0'))
    print('PASS 140 unchanged, 40 valid controls, 170 rejected mismatches, 374 reader tests')


if __name__ == '__main__':
    verify()
