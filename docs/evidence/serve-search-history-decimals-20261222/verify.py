"""Audit paginated file-search receipts, before and after, without executing requests."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-history-declarations-20261222'
FILTER = 'read/Invalid file search filter'
LIMIT = 'read/Invalid file search limits'
HIT = 'read/Invalid file search receipt'
PAGE = 'page/Inexact file search history constraint'
SCORE = 'read/Inexact file search score'
GET = 'read/Invalid recovery HTTP response'
SSE = 'read/Invalid recovery event'
OK = 'delivered'


def decision(seed, rule, mode, python, old):
    if rule in ('over-score', 'rounded-score'):
        if old:
            return OK
        if python:
            return SCORE
        return GET if mode in ('get', 'lookup') else SSE
    if not python and not old and rule in ('larger', 'smaller', 'strict-floor'):
        return PAGE
    if python:
        if rule == 'strict-floor' or old and rule in ('floor', 'below', 'boundary', 'native-score'):
            return LIMIT
        if old and rule in ('absent', 'eq', 'larger', 'smaller', 'member', 'nonmember', 'nested'):
            return FILTER
    if rule in ('below', 'absent', 'nonmember') or rule == 'limit' and seed == 'thor':
        return HIT
    if rule == ('larger' if python else 'smaller'):
        return HIT
    return OK


def expected(key, python, old):
    seed, rule, _, _, mode = key.split('/')
    result = decision(seed, rule, mode, python, old)
    reads = [] if result == PAGE else [mode != 'get']
    sequence, terminal = 13 if mode == 'numeric' else None, False
    if mode != 'get' and result not in (PAGE, FILTER, LIMIT):
        if mode == 'lookup':
            reads.append(False)
        terminal = result == OK and mode != 'lookup'
        sequence = 14 if terminal else 13 if mode == 'numeric' else 1
    return [reads, result, terminal, sequence]


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def inputs():
    previous = read(PRIOR/'readback.json')
    info = read(HERE/'readback.json')
    assert info['previous_archive_sha256'] == previous['final_archive_sha256'] != info['final_archive_sha256']
    assert len(info['files']) == 8 and info['files'].keys() == previous['files'].keys()
    assert sorted(p for p, h in info['files'].items() if previous['files'][p] != h) == info['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    pages = read(HERE/'pages.json')
    assert pages['old'] == read(PRIOR/'pages.json')['new']
    assert pages['old'].keys() == pages['new'].keys() == {
        'tools/serve_responses/write_client.' + lang for lang in ('mjs', 'py')}
    assert [p for p, h in pages['new'].items() if pages['old'][p] != h] == [
        'tools/serve_responses/write_client.mjs']
    for path, digest in (info['files'] | pages['new']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path
    assert read(PRIOR/'host-link.json')['binary'] == (
        '43ee8a0e1ee11f302e0b52f1301095fcd1b33d6cbbdc63b16a05182a9832071a')
    assert len(read(HERE/'native.json.gz')) == 192
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan) == 384 and sum(case['beta'] for case in plan.values()) == 192
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '5621a8bda8114e4d4b1841d99c209192fca12fe39b7428194416eaf2ba13e2c6')
    return plan


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    plan = inputs()
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    changes = Counter()
    for side in ('old', 'new'):
        data = read(HERE/(side+'.json.gz'))
        assert set(data) == set(versions)
        counts = Counter()
        for tag, result in data.items():
            python = tag.startswith('python-')
            assert result.pop('tag') == tag
            assert set(result) == ({'sync', 'asynchronous'} if python else {'node'})
            for run in result.values():
                assert run.keys() == plan.keys()
                for key, row in run.items():
                    want = expected(key, python, side == 'old')
                    assert json.dumps(row) == json.dumps(want), (side, tag, key, row, want)
                    counts[row[1]] += 1
                    final = expected(key, python, False)[1]
                    allowed = plan[key]['valid'] and not (not python and key.split('/')[1] == 'smaller')
                    assert (final == OK) == allowed, key
                    if (row[1] == OK) != allowed:
                        changes['blocked' if allowed else 'released'] += 1
        assert counts == ({OK: 1284, HIT: 252, FILTER: 1344, LIMIT: 960} if side == 'old' else
                          {OK: 2052, HIT: 972, SCORE: 384, SSE: 48, GET: 48, LIMIT: 192, PAGE: 144})
        print(side, counts)
    assert changes == dict(blocked=1344, released=576)
    print('before', changes)
