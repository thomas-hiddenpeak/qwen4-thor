"""Check the raw answer projections, transforms and cursor positions for each SDK."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-search-history-exact-20261222'
OK = 'delivered'
TEXT = 'read/Invalid output_text projection'
NUMBER = 'read/Inexact file search score'
GET = 'read/Invalid recovery HTTP response'
EVENT = 'read/Invalid recovery event'


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    old, new = [read(d/'readback.json') for d in (PREV, HERE)]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert new['files'].keys() == old['files'].keys() and len(new['files']) == 8
    assert [k for k in old['files'] if new['files'][k] != old['files'][k]] == new['changed'] == [
        'tools/serve_responses/stream_client.mjs']
    pages = read(HERE/'pages.json')
    assert pages['old'] == pages['new'] == read(PREV/'pages.json')['new']
    for path, digest in (new['files'] | pages['new']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path


def expected(key, tag, current):
    seed, variant, origin, route, mode = key.split('/')
    raw_stream = mode in ('stream', 'numeric')
    python = tag.startswith('python-')
    valid = variant in ('absent','null','same','parts')
    result = OK if valid else TEXT
    if variant in ('score','both'):
        result = NUMBER if python else EVENT if raw_stream else GET
    # The new SDK's dedicated beta JSON method retains the original field.
    elif (not current and not python and not raw_stream and
          (tag, route, mode) != ('node-7.47.0', 'beta', 'get')):
        result = OK
    terminal = valid and raw_stream
    seq = None if mode == 'get' else 14 if terminal else 13 if mode == 'numeric' else 1
    return [dict(get=[False], lookup=[True,False]).get(mode,[True]), result, terminal, seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '42e7e9ebecb20da87782e33afd137335395ce0660bd766f810d0a54515fc507e')
    assert len(plan) == 168 and sum(row['beta'] for row in plan.values()) == 84
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old, new = [read(HERE/(side+'.json.gz')) for side in ('old','new')]
    assert old.keys() == set(versions)
    assert new.keys() == {k for k in versions if k.startswith('node-')}
    # Reuse the original Python receipts after verifying identical reader/page bytes.
    new.update({k:dict(v) for k,v in old.items() if k.startswith('python-')})
    totals, changes = Counter(), Counter()
    for tag, result in new.items():
        assert result.pop('tag') == old[tag].pop('tag') == tag
        assert old[tag].keys() == result.keys() == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
        for access, rows in result.items():
            before = old[tag][access]
            assert rows.keys() == before.keys() == plan.keys()
            for key, row in rows.items():
                assert json.dumps(row) == json.dumps(expected(key, tag, True)), (tag,key,row)
                assert json.dumps(before[key]) == json.dumps(expected(key, tag, False)), (tag,key,before[key])
                assert (row[1] == OK) == plan[key]['valid']
                totals[row[1]] += 1
                if before[key] != row:
                    assert (before[key][1], row[1]) == (OK,TEXT)
                    changes[tag,key.split('/')[-1]] += 1
    assert totals == {OK:600, TEXT:760, NUMBER:256, GET:32, EVENT:32}
    assert changes == {('node-6.34.0','lookup'):20, ('node-6.34.0','get'):20,
                       ('node-7.47.0','lookup'):20, ('node-7.47.0','get'):10}
    print('checked reads',sum(totals.values()),'delivered',totals[OK],'corrected',sum(changes.values()))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
