"""Verify operation settings, exact request counts and the last confirmed cursor."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-raw-probabilities-20261222'
OK = 'delivered'
ERRORS = {
    'flags':'Response flag differs from original operation',
    'store':'Response flag differs from original operation',
    'tags':'Response metadata differs from original operation',
    'temperature':'Response differs from original settings',
    'choice':'Response tool choice differs from request',
    'missing':'Response tool choice differs from request',
    'parallel':'Response tool limits differ from request',
    'limit':'Response tool limits differ from request',
    'tools':'Expected empty initial tool catalog',
}


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys() == current['files'].keys() and len(current['files']) == 8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k] != v) == sorted(
        current['changed']) == ['tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h, p


def expected(name, old):
    origin, rule, route, mode = name.split('/')
    delivered = rule == 'same'
    if old and mode in ('lookup','prefix','live') and rule != 'temperature':
        if origin == 'background':
            delivered |= mode != 'lookup' and rule == 'tags'
        else:
            delivered |= not (rule == 'store' and origin == 'explicit')
    terminal = delivered and mode in ('resume','live')
    calls = [True]
    if mode == 'get':
        calls, seq = [False], None
    elif mode == 'prefix' and not delivered:
        seq = 0
    elif mode in ('lookup','prefix'):
        calls, seq = [True,False], 1
    elif terminal:
        seq = 9
    else:
        seq = 8 if mode == 'resume' else 1
    return [calls, OK if delivered else ERRORS[rule], terminal, seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan) == 300 and sum(r['beta'] for r in plan.values()) == 150
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '1e5b8dfe9978185897f774ca292927d55b5507b95b0effa07821665a4deb2d2d')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old, new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys() == new.keys() == set(versions)
    by_mode, fixed, totals = Counter(), Counter(), Counter()
    for tag, result in new.items():
        assert all(d[tag].pop('tag') == tag for d in (old,new))
        access = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert result.keys() == old[tag].keys() == access
        for name, rows in result.items():
            earlier = old[tag][name]
            assert rows.keys() == earlier.keys() == plan.keys()
            for key, row in rows.items():
                assert json.dumps(row) == json.dumps(expected(key, False)), (key, row)
                assert json.dumps(earlier[key]) == json.dumps(expected(key, True)), (key, earlier[key])
                assert (row[1] == OK) == plan[key]['valid']
                totals[row[1] == OK] += 1
                if earlier[key][1] == OK and row[1] != OK:
                    fixed[key.split('/')[0]] += 1
                    by_mode[key.split('/')[-1]] += 1
    assert totals == {True:300,False:2700}
    assert fixed == {'implicit':480,'explicit':420,'background':40}
    assert by_mode == {'lookup':300,'live':320,'prefix':320}
    print('checked',sum(totals.values()),'delivered',totals[True],'corrected',sum(fixed.values()),by_mode)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
