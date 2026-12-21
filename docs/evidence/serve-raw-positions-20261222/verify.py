"""Account for each original GET, delivered event, refusal and last verified position."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-search-raw-answer-20261222'
OK = 'delivered'
RANGE = 'read/Invalid annotation range'
SPAN = 'read/Invalid file search citation span'
MESSAGE = 'read/Stream differs from message text'
BAD = 'read/Invalid recovery event JSON'
POSITION = 'read/Invalid recovery position'
EVENT = 'read/Invalid recovery event'
GET = 'read/Invalid recovery HTTP response'


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous = read(PREV/'readback.json')
    first = read(HERE/'readback-first.json')
    current = read(HERE/'readback.json')
    for package in (first, current):
        assert package['previous_archive_sha256'] == previous['final_archive_sha256'] != package['final_archive_sha256']
        assert previous['files'].keys() == package['files'].keys() and len(package['files']) == 8
        assert sorted(k for k,v in package['files'].items() if previous['files'][k] != v) == sorted(
            package['changed']) == ['tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    assert [p for p,h in first['files'].items() if current['files'][p] != h] == [
        'tools/serve_responses/stream_client.py']
    pages = read(HERE/'pages.json')
    assert pages['old'] == pages['new'] == read(PREV/'pages.json')['new']
    for p,h in (current['files'] | pages['new']).items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h, p


def expected(tag, key, stage):
    seed, label, form, origin, route, mode = key.split('/')
    stream = mode in ('numeric','stream')
    untyped = tag.startswith('python-2.') and label == 'annotation'
    result = OK
    if form == 'bad-json':
        result = BAD
    elif form == 'shift':
        result = MESSAGE if mode == 'stream' else SPAN
    elif form == 'rounded' and stage != 'old':
        result = POSITION if tag.startswith('python-') else EVENT if stream else GET
    elif untyped and stage != 'new':
        result = RANGE
    terminal = result == OK and stream
    seq = None if mode == 'get' else 14 if terminal else 13 if mode == 'numeric' else 1
    return [dict(get=[False], lookup=[True,False]).get(mode,[True]), result, terminal, seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        'f662f21a0f91d02a56750166ee47504d7a46c99e2f806170ceb4a9d32fcaad88')
    assert len(plan) == 176 and sum(v['beta'] for v in plan.values()) == 88
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old, extra, first, new = [read(HERE/(side+'.json.gz')) for side in ('old','extra','first','new')]
    assert old.keys() == extra.keys() == first.keys() == set(versions)
    assert new.keys() == {t for t in versions if t.startswith('python-')}
    # Only Python changed between the first and final attempts.
    new.update({k:dict(v) for k,v in first.items() if k.startswith('node-')})
    totals, changes = Counter(), Counter()
    for tag, result in new.items():
        assert all(d[tag].pop('tag') == tag for d in (old,extra,first,new))
        access = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert all(d[tag].keys() == access for d in (old,extra,first,new))
        for name, rows in result.items():
            prior = dict(old[tag][name])
            supplement = extra[tag][name]
            assert len(prior) == 164 and len(supplement) == 12
            for key, value in supplement.items():
                assert key.split('/')[1] in ('tool','slot','content') and '/exponent/' in key
                # Initial zero exponent fixture spelled 00e-1. Preserve as a JSON negative.
                prior[key.replace('/exponent/','/bad-json/')] = prior[key]
                prior[key] = value
            assert rows.keys() == plan.keys() == prior.keys() == first[tag][name].keys()
            for key, row in rows.items():
                attempt = first[tag][name][key]
                for stage, observed in [('old',prior[key]),('first',attempt),('new',row)]:
                    assert json.dumps(observed) == json.dumps(expected(tag,key,stage)), (stage,tag,key,observed)
                assert (row[1] == OK) == plan[key]['valid']
                totals[row[1]] += 1
                if (prior[key][1] == OK) != (row[1] == OK):
                    changes['restored' if row[1] == OK else 'blocked'] += 1
                if attempt != row:
                    assert attempt[1] == RANGE and row[1] == OK
                    changes['second'] += 1
    assert totals == {OK:1040, BAD:120, SPAN:120, MESSAGE:40, POSITION:352, EVENT:72, GET:16}
    assert changes == {'blocked':424, 'restored':32, 'second':32}
    callbacks = read(HERE/'callback.json')
    assert callbacks == {v:[dict(status=s, reads=[['GET','error']], sequence=0)
                             for s in (200,307,429,503)] for v in versions if v.startswith('node-')}
    print('paired reads',sum(totals.values()),'delivered',totals[OK],'changes',changes,'callbacks',8)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
