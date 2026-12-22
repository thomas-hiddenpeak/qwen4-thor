"""Verify the staged eight-file archive and both sets of per-route SDK outcomes."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-prompt-scores-20261222'

def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys() == current['files'].keys() and len(current['files']) == 8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k] != v) == sorted(
        current['changed']) == ['tools/serve_responses/stream_client.d.mts','tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest() == h, p


def expected(key, old):
    source,rule,mode,route = key.split('/')
    assert route in ('ordinary','beta')
    invalid = dict(file='Invalid file search receipt',web='Invalid web search receipt',
                   python='Wrong interpreter output visibility')[source]
    outcome = 'cancelled' if rule in ('closed','failure','interrupted','page') else 'completed'
    if rule in ('leaked','lost','missing','closed-missing','excess','bad-url','images-only',
                'projected','foreign-image','premature'):
        outcome = invalid
    outcome = {
        'wrong-id':'Invalid stored Response identity',
        'invalid-selector':'Invalid include selectors',
        'unfinished-time':'Conflicting response terminal details',
        'citation':'Conflicting file search names',
        'undeclared':'Undeclared file search',
        'foreign':'Response search declaration or computer tool differs from request',
        'bad-log':'Invalid interpreter logs',
    }.get(rule,outcome)
    if rule=='premature' and source=='python':
        outcome = 'Premature interpreter output'
    if old and mode=='cancel':
        if rule in ('finished','closed','citation','bad-log','failure','images-requested','mixed-request') or (
                source=='web' and rule=='interrupted'):
            outcome = invalid
        if rule in ('missing','images-only','projected'):
            outcome = 'completed'
        if rule=='closed-missing':
            outcome = 'cancelled'
    calls = [] if rule=='invalid-selector' else ['POST' if mode=='cancel' else 'GET']
    seq = dict(file=81,python=18,web=16)[source] if mode=='resume' else None
    return [calls,outcome,mode=='resume',seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==124 and sum(v['beta'] for v in plan.values())==62
    assert sha256(json.dumps(plan).encode()).hexdigest()==(
        '64f06093f5b379cbca4700882534c62390c2b8e1b4d895170729bd0480dc7fa5')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old,new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys()==new.keys()==set(versions)
    totals,methods,positions = Counter(),Counter(),Counter()
    for tag,result in new.items():
        assert all(d[tag].pop('tag')==tag for d in (old,new))
        access = {'node'} if tag.startswith('node-') else {'sync','asynchronous'}
        assert result.keys()==old[tag].keys()==access
        for name,rows in result.items():
            earlier = old[tag][name]
            assert rows.keys()==earlier.keys()==plan.keys()
            for key,row in rows.items():
                assert json.dumps(row)==json.dumps(expected(key,False)), (tag,key,row)
                assert json.dumps(earlier[key])==json.dumps(expected(key,True)), (tag,key,earlier[key])
                case = plan[key]
                assert (row[1] in ('completed','cancelled'))==case['valid']
                totals[earlier[key][1] in ('completed','cancelled'),case['valid']] += 1
                methods.update(row[0])
                if case['mode']!='cancel':
                    assert row==earlier[key]
                if row[2]:
                    assert row[3]==case['last']
                    positions[row[3]] += 1
    assert totals=={(True,True):380,(False,True):200,(True,False):160,(False,False):500}
    assert methods=={'GET':400,'POST':780} and positions=={81:20,18:40,16:40}
    print('checked',sum(totals.values()),totals,methods,positions)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
