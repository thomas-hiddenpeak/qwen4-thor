"""Recheck each original, new and already-parsed callback result and cursor."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-foreground-recovery-20261222'
TOOL = 'tool'
TEXT = 'answer'
STATUS = {'401','404','429','503'}
ERRORS = {
    'id':'Invalid terminal response identity',
    'choice':'Response tool choice differs from request',
    'metadata':'Response metadata differs from original operation',
    'status':'Response has no terminal status',
    'duplicate':'Invalid recovery JSON response',
    'partial':'Invalid recovery HTTP response',
    'media':'Invalid recovery HTTP response',
}


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys() == current['files'].keys() and len(current['files']) == 8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k] != v) == sorted(
        current['changed']) == ['tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h, p


def expected(key, row, old):
    name, route, kind = key.split('/')
    assert row['raw'] == (kind == 'raw') and row['beta'] == (route == 'beta')
    if name in STATUS:
        outcome = name
    elif old and row['raw']:
        outcome = 'Replay changed response identity'
    elif row['include']:
        variant = name.partition('-')[2]
        valid = name == 'baseline' or variant in ('zero','signed','small','whole-byte','zero-byte','exponent-byte')
        assert row['valid'] == valid
        if row['raw'] and not valid:
            outcome = 'Invalid recovery token probability'
        elif variant in ('large','overflow'):
            outcome = 'Invalid token or logprob'
        elif variant == 'large-byte':
            outcome = 'Invalid probability token bytes'
        else:
            outcome = TEXT
    elif name == 'tool' or not row['raw'] and name in ('duplicate','partial','media'):
        outcome = TOOL
    else:
        outcome = ERRORS[name]
    request_id = 'req_saved' if outcome in STATUS or outcome in (TOOL,TEXT) else None
    return [[True,False],outcome,request_id,1]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan) == 188
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '4676b3e8452161bf4ecaa93d71277634b00aacfeda4a488bae1b3f99450c10bb')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old, new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys() == new.keys() == set(versions) and len(versions)==4
    totals = Counter()
    for tag, result in new.items():
        assert all(d[tag].pop('tag') == tag for d in (old,new))
        assert result.keys() == old[tag].keys() == {'sync','asynchronous'}
        for name, rows in result.items():
            earlier = old[tag][name]
            assert rows.keys() == earlier.keys() == plan.keys()
            for key, row in rows.items():
                case = plan[key]
                assert json.dumps(row) == json.dumps(expected(key,case,False)), (tag,name,key,row)
                assert json.dumps(earlier[key]) == json.dumps(expected(key,case,True)), (tag,name,key,earlier[key])
                if case['raw']:
                    assert (row[1] in (TOOL,TEXT)) == case['valid']
                    totals[row[1] if row[1] in (TOOL,TEXT) else 'http' if row[1] in STATUS else 'rejected'] += 1
                else:
                    assert earlier[key] == row
                    totals['typed'] += 1
                    if not case['valid'] and row[1] in (TOOL,TEXT):
                        totals['lost'] += 1
    assert totals == {TEXT:208,TOOL:16,'http':64,'rejected':464,'typed':752,'lost':304}
    print('checked',len(plan)*8,totals)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
