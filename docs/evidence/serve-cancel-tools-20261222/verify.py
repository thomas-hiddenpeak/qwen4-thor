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
                   python='Wrong interpreter output visibility',program='Wrong interpreter output visibility')[source]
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
    if rule in ('running','searching','no-status'):
        outcome = 'Invalid search terminal'
        if source=='web' and rule=='no-status':
            outcome = invalid
        if source=='python':
            outcome = 'Unfinished interpreter in terminal'
    if rule=='skipped' or rule.startswith('unbounded-'):
        outcome = 'cancelled'
    if rule in ('over-limit','failed-after-limit'):
        outcome = 'Native tool call budget exceeded'
    if rule.startswith('denied') or (rule=='undeclared' and source=='python'):
        outcome = 'Hosted call conflicts with request'
        if source=='web' and rule!='denied-failure':
            outcome = invalid
    if rule=='failed':
        outcome = 'failed'
    if rule=='truncated':
        outcome = 'incomplete'
    if old and mode=='cancel':
        if rule in ('over-limit','failed-after-limit','skipped','truncated','denied','denied-truncation') or (
                source=='python' and (rule=='undeclared' or rule.startswith('unbounded-'))):
            outcome = invalid
        if rule in ('failed','denied-failure'):
            outcome = 'failed' if source=='file' else invalid
        if rule in ('no-status','searching','running') and source!='python':
            outcome = 'cancelled' if source=='file' else invalid
        if rule in ('finished','closed','citation','bad-log','failure','images-requested','mixed-request') or (
                source=='web' and rule=='interrupted'):
            outcome = invalid
        if rule in ('missing','images-only','projected'):
            outcome = 'completed'
        if rule=='closed-missing':
            outcome = 'cancelled'
    if rule in ('admission','admitted'):
        outcome = invalid if old else 'cancelled' if rule=='admitted' else 'Native tool call budget exceeded'
    if source=='program':
        outcome = 'cancelled'
        if rule in ('fresh','resume'):
            outcome = invalid if old and mode=='cancel' else 'completed'
        if not old:
            if rule.endswith('-one'):
                outcome = 'Native tool call budget exceeded'
            elif rule.endswith('-box'):
                outcome = 'Tool container differs from request'
            elif rule.endswith('-denied') or rule=='opaque':
                outcome = 'Hosted call conflicts with request'
    calls = [] if rule=='invalid-selector' else ['POST' if mode=='cancel' else 'GET']
    seq = dict(file=81,python=18,web=16)[source] if mode=='resume' else None
    return [calls,outcome,mode=='resume',seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==226 and sum(v['beta'] for v in plan.values())==113
    assert sha256(json.dumps(plan).encode()).hexdigest()==(
        '85f3de722ca6469cbc86e3f910621704c7dfda23e462bc1c72d202b7b1c18110')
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
                assert (row[1] in ('completed','cancelled','failed','incomplete'))==case['valid']
                totals[earlier[key][1] in ('completed','cancelled','failed','incomplete'),case['valid']] += 1
                methods.update(row[0])
                if case['mode']!='cancel':
                    assert row==earlier[key]
                if row[2]:
                    assert row[3]==case['last']
                    positions[row[3]] += 1
    assert totals=={(True,True):540,(False,True):440,(True,False):380,(False,False):900}
    assert methods=={'GET':460,'POST':1740} and positions=={81:20,18:40,16:40}
    # The first candidate ran before an explicit interpreter limit was
    # supplied. Its original Python pairs are legal controls, not overages.
    baseline = read(HERE/'first-head.json.gz')
    bad_usage = read(HERE/'invalid-usage.json.gz')
    misses = changed = observed = 0
    for tag,result in baseline.items():
        for name,rows in result.items():
            if name=='tag':
                continue
            initial = bad_usage[tag][name]
            assert len(rows)==186 and len(initial)==188
            for key,row in rows.items():
                source,rule,mode,route = key.split('/')
                mapped = key
                if source=='python' and rule in ('over-limit','failed-after-limit'):
                    mapped = key.replace('/'+rule+'/', '/unbounded-'+rule+'/')
                if row!=new[tag][name][mapped]:
                    assert row[1] in ('failed','incomplete','cancelled') and not plan[mapped]['valid']
                    misses += 1
                if row!=initial[key]:
                    assert rule in ('denied-truncation','truncated') and initial[key][1]=='Missing response usage'
                    changed += 1
                observed += 1
    assert (observed,misses,changed)==(1860,340,120)
    print('checked',sum(totals.values()),totals,methods,positions)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
