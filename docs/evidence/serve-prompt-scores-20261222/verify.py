"""Verify the staged eight-file archive and both sets of per-route SDK outcomes."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-effective-settings-20261222'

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
    plain = mode in ('get','direct','deliver','keyed-json')
    skipped = False
    status = 'returned'
    mismatch = 'Response top_logprobs differs from request'
    moved = 'Response prompt differs from request or stream'
    hidden = 'Missing or unexpected logprobs'
    if old:
        # The baseline treats a missing count as zero. A mismatched
        # opening frame can prevent the lookup or the suffix GET.
        implicit = rule in ('inherited','hidden','excess') or (
            source!='answer' and rule in ('wrong-top','wrong-version'))
        if implicit:
            status = mismatch
            skipped = not plain
        if rule=='wrong-top':
            if source=='answer':
                status = mismatch
            elif plain:
                status = 'returned' if source=='tool' else hidden
        if source=='answer' and rule=='wrong-version' and not plain:
            status = moved
        if rule in ('include-only','unexpected'):
            status = hidden
    else:
        status = {'wrong-top':'Response top_logprobs differs from prompt',
                  'wrong-version':moved, 'unexpected':hidden,
                  'missing':'Logprobs do not match visible content',
                  'excess':'Invalid top_logprobs candidates'}.get(rule,status)
    if source=='pending':
        status = 'pending'
        if not old and rule.endswith('wrong-top'):
            status = 'Response top_logprobs differs from prompt'
        if not old and rule.endswith('wrong-version'):
            status = moved
    if source=='scores':
        if rule in ('partial','partial-empty','partial-excess'):
            status = 'Invalid top_logprobs candidates' if rule=='partial-excess' and not old else 'returned'
        if rule.startswith('mixed'):
            status = 'Unexpected reasoning projection' if rule=='mixed-leak' else 'returned'
            if old:
                status = mismatch if rule=='mixed-clear' else 'Unexpected reasoning projection'
        if rule.startswith(('bg-','cancel')):
            status = {'bg-leak':hidden, 'bg-missing':'Logprobs do not match visible content',
                      'cancel-missing':'Logprobs do not match visible content'}.get(rule,'returned')
            if old:
                status = mismatch
                skipped = True
        if rule=='keyed-hidden':
            status = mismatch if old else 'returned'
        if mode.startswith('keyed') and not old:
            # Without an explicit selector these are receipt GETs with redaction.
            if rule in ('inherited','include-only','excess') or (
                    mode=='keyed' and rule in ('wrong-top','wrong-version')):
                status = hidden
            if rule=='missing':
                status = 'returned'
    calls = [] if route=='local' or skipped and mode in ('suffix','lookup') else [
        'POST' if mode.startswith('keyed') or mode=='cancel' else 'GET']
    terminal = status=='returned' and mode in ('live','suffix')
    seq = None
    if mode in ('lookup','live','suffix') and not skipped:
        seq = 2 if source=='tool' and mode!='lookup' else 1
        if terminal:
            seq = dict(answer=17,scores=9,tool=30)[source]
    if rule.startswith('bg-') and not old:
        seq = 10 if terminal else 2
    return [calls,status,terminal,seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==311 and sum(v['beta'] for v in plan.values())==126
    assert sha256(json.dumps(plan).encode()).hexdigest()==(
        '7db0e5e05e6ea66695938cb18faeb1feaf35bee0890eb02c72e39652d8adc8a1')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old,new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys()==new.keys()==set(versions)
    totals,old_http,new_http,positions = Counter(),Counter(),Counter(),Counter()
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
                assert (row[1] in ('returned','pending'))==case['valid']
                totals[earlier[key][1] in ('returned','pending'),case['valid']] += 1
                old_http.update(earlier[key][0])
                new_http.update(row[0])
                if case['mode']=='suffix':
                    positions[row[3]] += 1
    assert totals=={(True,True):780,(False,True):680,(True,False):420,(False,False):1230}
    assert old_http=={'GET':1320,'POST':840} and new_http=={'GET':1680,'POST':840}
    assert positions=={1:140,2:40,9:100,17:40,30:40}
    print('checked',sum(totals.values()),totals,old_http,new_http,positions)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
