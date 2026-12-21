"""Verify exact comparisons against the prior file search captures and cursor controls."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent/'serve-search-history-decimals-20261222'
base = runpy.run_path(str(PREVIOUS/'verify.py'))
read = base['read']
OK, HIT, PAGE, LIMIT = (base[s] for s in ('OK', 'HIT', 'PAGE', 'LIMIT'))
ADDED = ('above', 'precise-in', 'precise-nin')
CHANGED = ('strict-floor', 'smaller', 'larger', *ADDED)


def expected(key, python, exact, valid):
    seed, rule, _, _, mode = key.split('/')
    if rule not in CHANGED:
        return base['expected'](key, python, False)
    if not exact and not python:
        return [[], PAGE, False, 13 if mode == 'numeric' else None]
    if not exact and rule == 'above':
        return base['expected'](key.replace('/above/', '/strict-floor/'), True, False)
    reads = dict(get=[False], lookup=[True, False]).get(mode, [True])
    terminal = valid and mode in ('stream', 'numeric')
    seq = None if mode == 'get' else 14 if terminal else 13 if mode == 'numeric' else 1
    return [reads, OK if valid else HIT, terminal, seq]


def verify_files():
    info, prior = (read(d/'readback.json') for d in (HERE, PREVIOUS))
    assert info['previous_archive_sha256'] == prior['final_archive_sha256'] != info['final_archive_sha256']
    assert info['files'].keys() == prior['files'].keys() and len(info['files']) == 8
    assert sorted(p for p, h in info['files'].items() if prior['files'][p] != h) == info['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    pages = read(HERE/'pages.json')
    assert pages['old'] == read(PREVIOUS/'pages.json')['new']
    assert pages['old'].keys() == pages['new'].keys() and len(pages['new']) == 2
    assert [p for p, h in pages['new'].items() if pages['old'][p] != h] == [
        'tools/serve_responses/write_client.mjs']
    for path, digest in (info['files'] | pages['new']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path
    checkpoints = read(HERE/'checkpoints.json')
    old, current = checkpoints['previous'], checkpoints['current']
    assert len(old) == 6 and old.items() <= current.items()
    assert len(current) == len(set(current.values())) == 12
    spellings = checkpoints['spellings']
    variants = dict(runpy.run_path(str(HERE/'checkpoints.py'))['variants']())
    assert len(spellings) == 44 and variants.keys() == spellings.keys()
    first = read(HERE/'spellings-first.json')
    assert len(first['node']) == 28 and first['node'].keys() == first['python'].keys()
    assert sum(first['node'][k] != v for k, v in first['python'].items()) == 22
    assert first['python'].items() <= spellings.items()
    for key, token in spellings.items():
        field, value = key.rsplit('/', 1)
        same = value in ('70000000000000001e-17', '7.0000000000000001E-1')
        assert (current[field] == token) == same, key
    assert all(len(bytes.fromhex(value)) == 32 for value in (current | spellings).values())


def compare(plan, side):
    previous = read(PREVIOUS/'new.json.gz')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    data = read(HERE/(side+'.json.gz'))
    assert set(data) == {v for v in versions if side != 'default' or v.startswith('node-')}
    counts, moves = Counter(), Counter()
    for tag, result in data.items():
        python = tag.startswith('python-')
        assert result.pop('tag') == previous[tag].pop('tag') == tag
        assert set(result) == set(previous[tag]) == ({'sync', 'asynchronous'} if python else {'node'})
        for variant, rows in result.items():
            prior = previous[tag][variant]
            assert set(prior) == {k for k in plan if k.split('/')[1] not in ADDED}
            assert set(rows) == (plan.keys() - prior.keys() if side == 'old' else plan.keys())
            for key, row in rows.items():
                valid = plan[key]['valid']
                want = expected(key, python, side == 'exact', valid)
                assert json.dumps(row) == json.dumps(want), (tag, key, row, want)
                counts[row[1]] += 1
                if side == 'exact':
                    assert (row[1] == OK) == valid
                if key in prior:
                    if side == 'default' or key.split('/')[1] not in CHANGED:
                        assert prior[key] == row, key
                    if prior[key] != row:
                        moves[prior[key][1], row[1]] += 1
    totals = {
        'old': {OK:192, HIT:192, PAGE:144, LIMIT:192},
        'default': {OK:372, HIT:156, PAGE:288, base['GET']:48, base['SSE']:48},
        'exact': {OK:2580, HIT:1500, base['SCORE']:384, base['GET']:48, base['SSE']:48},
    }
    assert counts == totals[side]
    assert moves == ({(LIMIT,HIT):192, (PAGE,HIT):96, (PAGE,OK):48} if side == 'exact' else {})
    print(side, sum(counts.values()), 'delivered', counts[OK], 'changes', moves)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    verify_files()
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['rows']())
    assert len(plan) == 456 and sum(r['beta'] for r in plan.values()) == 228
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '340032c2200bd405674670d4695336205c0b7da720fee83d3c5b8245d21b1440')
    for side in ('old', 'default', 'exact'):
        compare(plan, side)
