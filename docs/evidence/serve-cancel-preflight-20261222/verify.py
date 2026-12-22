"""Check the cancellation decision, selectors and method counts from the saved observations."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-program-dispatch-20261222'

def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == '.gz' else p.read_bytes())


def packages():
    previous, current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256'] == previous['final_archive_sha256'] != current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/serve_responses/stream_client.mjs',
        'tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


LOCAL = {
    **{name:'Invalid or mismatched local tool history' for name in (
        'wrong-history','missing-reference','extra-reference','duplicate-reference',
        'empty-history','duplicate-parent')},
    **{name:'Invalid or mismatched original program dispatch' for name in (
        'ended-parent','dispatch-id','dispatch-duplicate','dispatch-missing')},
    'dispatch-tools':'Invalid original program response',
    'replaced-result':'Tool result differs from declaration',
    'approval':'Invalid MCP approval request',
    'approval-invalid':'Invalid MCP approval request',
    'moderation-mode':'Invalid moderation mode',
}
FOLLOW = {'lost':'lost','receipt-id':'Invalid stored Response identity',
          'receipt-parent':'Unexpected or ended program'}
SINGLE = ('complete','cancelled','no-history','no-proof','reference','opaque')
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def check(side):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==152
    assert sha256(json.dumps(plan).encode()).hexdigest()=='34d4d2f573b0fd766f70201ef2004e05671bd9e678d9c9dccc1508ec42d3e813'
    totals = Counter()
    old = side=='old'
    for tag in TAGS:
        modes = ['node'] if tag.startswith('node-') else ['sync','asynchronous']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        local = dict(LOCAL)
        local['schema-reference'] = ('Invalid response schema root' if tag.startswith('node-')
                                     else 'Invalid local response schema reference')
        for mode in modes:
            rows = data[tag][mode]
            assert rows.keys()==plan.keys()
            wrong = ('previous-target','previous-no-history','mcp-name','mcp-label','mcp-arguments',
                     'mcp-choice','mcp-receipt','mcp-without-proposal','mcp-denied','mcp-executed',
                     'mcp-result-invalid','mcp-result-content','mcp-cut-label','mcp-cut-name',
                     'mcp-cut-args','mcp-cut-two')
            valid = ('mcp-same','mcp-unrelated','mcp-unresolved','mcp-partial','mcp-prior','mcp-no-history',
                     'mcp-result-approved','mcp-cut-match','mcp-cut-unresolved','mcp-cut-no-decision')
            for rule in (*wrong,*valid):
                for route in ('ordinary','beta'):
                    key = '/'.join(('target',rule,route))
                    assert plan[key]['beta']==(route=='beta')
                    error = ('Cancellation targets the previous response' if rule.startswith('previous-')
                             else 'Conflicting local MCP approval records')
                    want = [['POST'],['cancelled']] if old or rule in valid else [[],[error]]
                    assert rows[key]==want,(tag,mode,key,rows[key],want)
                    totals[tuple(rows[key][0])] += 1
            for parent in ('previous_response_id','conversation'):
                for rule in (*local,*FOLLOW,*SINGLE):
                    for route in ('ordinary','beta'):
                        key = '/'.join([parent,rule,route])
                        assert plan[key]['beta']==(route=='beta') and plan[key]['body'][parent]
                        if rule in local:
                            want = [['POST','GET'],[local[rule]]*2] if old else [[],[local[rule]]]
                        elif rule in FOLLOW:
                            want = [['POST','GET'],[FOLLOW[rule],'completed']]
                        else:
                            want = [['POST'],['cancelled' if rule=='cancelled' else 'completed']]
                        assert rows[key]==want,(tag,mode,key,rows[key],want)
                        totals[tuple(rows[key][0])] += 1
    assert totals==({('POST','GET'):760, ('POST',):760} if old else
                    {():960,('POST','GET'):120,('POST',):440})
    print(side,totals)


def adjacent():
    before = read(HERE.parent/'serve-cancel-tools-20261222/new.json.gz')
    after = read(HERE/'adjacent.json.gz')
    assert set(before)==set(after)==set(TAGS)
    total = 0
    for tag,record in before.items():
        assert after[tag].keys()==record.keys() and record['tag']==after[tag]['tag']==tag
        for mode,rows in record.items():
            if mode=='tag':
                continue
            wanted = {k:v for k,v in rows.items() if k.split('/')[2]=='cancel'}
            assert len(wanted)==180 and after[tag][mode]==wanted
            total += len(wanted)
    assert total==1800
    print('unchanged cancellation snapshots',total)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    check('old')
    check('new')
    adjacent()
