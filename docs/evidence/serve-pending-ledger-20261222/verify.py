"""Verify the recovered status, trusted ID, and sole request for each SDK reply."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-cancel-preflight-20261222'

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


TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PENDING = ('complete','opaque','no-history','reference','mcp-same','mcp-partial')
DISPATCH = 'Invalid or mismatched original program dispatch'
PARENT = 'Stored response reuses its previous response ID'
CONFLICT = {
    **{name:'Invalid or mismatched local tool history' for name in ('wrong-history','missing-reference')},
    'dispatch-id':DISPATCH, 'dispatch-duplicate':DISPATCH,
    'replaced-result':'Tool result differs from declaration',
    'moderation-mode':'Invalid moderation mode',
    'prior-id':PARENT,
    **{name:'Conflicting local MCP approval records' for name in ('mcp-name','mcp-denied','mcp-cut-args')},
}


def check(side):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==168
    assert sha256(json.dumps(plan).encode()).hexdigest()=='7d87a5de16a575c7227c0733afc60b4abffe2f203213f174e4c3c6a170aa0f05'
    totals = Counter()
    old = side=='old'
    for tag in TAGS:
        modes = ['node'] if tag.startswith('node-') else ['sync','asynchronous']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        for mode in modes:
            rows = data[tag][mode]
            assert rows.keys()==plan.keys()
            for key, row in plan.items():
                rule,state,method,route = key.split('/')
                lookup = method=='key'
                assert lookup==row['lookup'] and row['beta']==(route=='beta')
                assert state==row['stored']['status']
                conflict = dict(CONFLICT)
                conflict['schema-reference'] = ('Invalid response schema root' if tag.startswith('node-')
                                                 else 'Invalid local response schema reference')
                conflict['original-id'] = 'Pending response reuses an earlier response ID' if lookup else DISPATCH
                receipt = 'Response context differs from request' if lookup else 'Invalid stored Response identity'
                result = None
                if rule in (*PENDING,'completed'):
                    result = state
                elif rule in conflict:
                    result = state if old else conflict[rule]
                elif rule == 'self-parent':
                    result = state if old else PARENT
                elif rule in ('receipt-id','wrong-response'):
                    result = receipt
                elif rule == 'original-terminal':
                    result = DISPATCH
                assert result
                trusted = (result==state or not lookup or (old and rule in ('wrong-response','original-terminal')))
                want = [['POST' if lookup else 'GET'],[result,row['id'] if trusted else None]]
                assert rows[key]==want,(tag,mode,key,rows[key],want)
                totals['POST' if lookup else 'GET'] += 1
                totals['error' if result!=state else state] += 1
                totals['withheld'] += int(not trusted)
    assert totals['POST']==totals['GET']==840
    assert totals['queued']==totals['in_progress']==(720 if old else 240)
    assert totals['completed']==(80 if old else 40)
    assert totals['error']==(160 if old else 1160)
    assert totals['withheld']==(40 if old else 580)
    print(side,totals)


def adjacent():
    before = read(PREV/'new.json.gz')
    assert before==read(HERE/'adjacent.json.gz') and set(before)==set(TAGS)
    total = sum(len(rows) for data in before.values() for k,rows in data.items() if k!='tag')
    assert total==1520
    print('unchanged cancellation cases',total)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    check('old')
    check('new')
    adjacent()
