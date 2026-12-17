"""Verify real SDK decision and request traces, not only aggregate pass counts."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'.git').exists())
PROOF = ROOT/'docs/evidence'
WIRE = PROOF/'serve-file-list-memory-20261217/wire.json.gz'
sys.path.insert(0,str(HERE))
from cases import boundaries, cases


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def verify():
    assert (HERE/'base.txt').read_text().strip()=='b60b85fd43cbd9d28ff0748bd3582982c2827245'
    data = load(HERE/'results.json.gz')
    prior = load(PROOF/'serve-files-complete-pages-20261217/results.json.gz')
    assert data['prior']==prior['controls'] and data['complete']==prior['after']
    versions = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert all(set(group)==versions for group in data.values())
    main, edge = cases(WIRE), boundaries(WIRE)
    assert len(main)==26 and len(edge)==5
    assert {k for k,v in main.items() if v['delay'] is not None}=={
        'ordinary','permitted','short','zero','cancel'}
    assert edge['one-second']['delay']==1000 and edge['over']['delay'] is None
    requests = Counter()
    results = Counter()
    for sdk in versions:
        for group in data.values():
            assert group[sdk]['version']==sdk.split('-')[1]
            assert set(group[sdk]['reports'])==({'async','sync'} if sdk.startswith('python') else {'async'})
        for mode in data['new'][sdk]['reports']:
            old = data['old'][sdk]['reports'][mode]
            assert old['short']['elapsed'] < 40
            for part,items in [('new',main),('boundary',edge)]:
                rows = data[part][sdk]['reports'][mode]
                assert set(rows)==set(items)-({'cancel'} if mode=='sync' else set())
                if part=='new':
                    assert set(old)==set(rows)
                    for key,row in old.items():
                        stopped = key in ('false','truncated','storage') or (
                            key=='top-level' and sdk=='node-6.34.0')
                        assert row['trace']==(['8'] if stopped else ['8','4'])
                        assert row['result']==('503' if stopped else 'ok')
                        requests['old']+=len(row['trace'])
                for key,row in rows.items():
                    spec=items[key]
                    expected='cancel' if spec['cancel'] else '503' if spec['delay'] is None else 'ok'
                    assert row['result']==expected, (sdk,mode,key,row)
                    assert row['trace']==(['8','4'] if expected=='ok' else ['8'])
                    if expected=='ok':
                        assert row['elapsed']>=spec['delay'], (sdk,mode,key,row)
                    else:
                        assert row['elapsed'] is None
                    requests[part]+=len(row['trace'])
                    results[expected]+=1
    assert requests=={'old':481,'new':296,'boundary':80}
    assert results=={'503':230,'ok':70,'cancel':6}
    print('Files: 306 cases, 185 unnecessary GETs removed, 6 cancellations, 496 controls matched')


if __name__=='__main__':
    verify()
