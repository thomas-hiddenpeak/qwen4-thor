"""Match each SDK outcome and cursor to the original and current-shape fixtures."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-raw-positions-20261222'
OK = 'delivered'
TOOL = 'Response tool choice differs from request'
SCORE = 'Invalid token or logprob'
BYTE = 'Invalid probability token bytes'
WIRE = 'Invalid recovery token probability'
EVENT = 'Invalid recovery event'
GET = 'Invalid recovery HTTP response'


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


def expected(tag, key, stage):
    name, route, mode = key.split('/')
    variant = name.partition('-')[2]
    stream = mode in ('stream','resume')
    python = tag.startswith('python-')
    valid = name == 'baseline' or variant in ('zero','signed','small','whole-byte','exponent-byte','zero-byte')
    if stage == 'legacy' and (mode != 'lookup' or python):
        result = TOOL
    elif stage == 'new' and not valid:
        result = WIRE if python else EVENT if stream else GET
    elif variant in ('large','overflow') or (not python and variant in ('string','false')):
        result = SCORE
    elif variant == 'large-byte' or (not python and variant in ('string-byte','false-byte')):
        result = BYTE
    else:
        result = OK
    terminal = result == OK and stream
    seq = None if mode == 'get' or (mode == 'stream' and result == TOOL) else (
        9 if terminal else 8 if mode == 'resume' else 1)
    return [dict(get=[False],lookup=[True,False]).get(mode,[True]),result,terminal,seq]


def compare():
    cases = runpy.run_path(str(HERE/'cases.py'))['cases']
    plan = dict(cases())
    assert len(plan) == 280 and sum(r['beta'] for r in plan.values()) == 140
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '514188e2acf8117f6876905515bc55b3021da2b0cc99269c8b089ea5b0a33bd8')
    assert sha256(json.dumps(dict(cases(True))).encode()).hexdigest() == (
        '6eedc3913879a6d4d724a2261596f89cc93b72b242fd8283d08261e4c2f1379f')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    legacy,old,new = [read(HERE/(s+'.json.gz')) for s in ('legacy','old','new')]
    assert legacy.keys() == old.keys() == new.keys() == set(versions)
    totals, changes, controls = Counter(), Counter(), Counter()
    for tag, result in new.items():
        assert all(d[tag].pop('tag') == tag for d in (legacy,old,new))
        access = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert all(d[tag].keys() == access for d in (legacy,old,new))
        for name, rows in result.items():
            prior, base = old[tag][name], legacy[tag][name]
            assert rows.keys() == prior.keys() == base.keys() == plan.keys()
            for key, row in rows.items():
                for stage, observed in [('legacy',base[key]),('old',prior[key]),('new',row)]:
                    assert json.dumps(observed) == json.dumps(expected(tag,key,stage)), (stage,tag,key,observed)
                assert (row[1] == OK) == plan[key]['valid']
                controls[base[key][1]] += 1
                totals[row[1]] += 1
                if prior[key][1] == OK and row[1] != OK:
                    changes[tag.split('-')[0]] += 1
    assert controls == {TOOL:2660, OK:84, SCORE:32, BYTE:24}
    assert totals == {OK:1040, WIRE:1408, EVENT:176, GET:176}
    assert changes == {'python':1024, 'node':128}
    print('checked',sum(totals.values()),'delivered',totals[OK],'corrected',changes)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
