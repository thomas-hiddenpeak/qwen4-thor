"""Verify the staged eight-file archive and both sets of per-route SDK outcomes."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-instructions-tools-20261222'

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
    valid = old or rule in ('original','nullable','preference','override','legacy_null','legacy_empty','legacy_omitted','legacy_ref')
    if valid:
        message = 'returned'
    elif rule in ('legacy_owner','legacy_store','legacy_version'):
        message = dict(legacy_owner='Response metadata differs from original operation',
                       legacy_store='Response flag differs from original operation',
                       legacy_version='Response prompt differs from request or stream')[rule]
    elif rule.startswith('missing-'):
        message = 'Missing native Response setting: ' + rule.removeprefix('missing-')
    else:
        attr = {'legacy_effort':'reasoning.effort','legacy_budget':'max_output_tokens'}.get(rule,rule)
        message = 'Response differs from native default: ' + attr
    calls = [] if route=='local' else ['POST' if mode.startswith('keyed') else 'GET']
    terminal = valid and mode in ('live','suffix')
    seq = None
    if mode in ('live','suffix','lookup'):
        extra = int(rule.startswith('legacy_') and mode!='lookup')
        seq = ((17 if source=='answer' else 29) if terminal else 1) + extra
    return [calls,message,terminal,seq]


def compare():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==700 and sum(v['beta'] for v in plan.values())==276
    assert sha256(json.dumps(plan).encode()).hexdigest()==(
        '3bdc1187884fc8149ebf89c5a08671cfe11eda7ac30ab657eae8730d2370d2bf')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    old,new = [read(HERE/(s+'.json.gz')) for s in ('old','new')]
    assert old.keys()==new.keys()==set(versions)
    totals,requests,positions = Counter(),Counter(),Counter()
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
                assert (row[1]=='returned')==case['valid']
                totals[case['source'],case['valid']] += 1
                requests.update(row[0])
                if case['mode']=='suffix':
                    positions[row[3]] += 1
    assert totals=={('answer',True):1200,('tool',True):1200,('answer',False):2140,('tool',False):2460}
    assert requests=={'GET':3680,'POST':1840}
    assert positions=={1:520,2:80,17:80,29:80,18:80,30:80}
    print('checked',sum(totals.values()),totals,requests,positions)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    compare()
