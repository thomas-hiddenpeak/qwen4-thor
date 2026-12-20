"""Validate snapshots against the original data, prior result index and exact GET sequence."""
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from scenarios import INDEX, scenarios, wire

VERSIONS = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def collect(plan, work, cases):
    settings = json.loads(plan.read_bytes())
    raw = wire(cases).encode()
    observed = {}
    for name in sorted(VERSIONS):
        sdk = settings['sdks'][name]
        target = work/(name+'.json')
        command = ([sdk,'-IB',HERE/'python_probe.py'] if name.startswith('python-') else
                   [settings['node'],HERE/'node_probe.mjs',sdk])
        result = subprocess.check_output(command,input=raw,timeout=60)
        records = json.loads(result)
        with target.open('xb') as stream:
            stream.write(result)
        observed[name] = records
    return observed


def verify(observations, cases):
    assert len(cases)==79 and set(observations)==VERSIONS
    baseline = read(HERE/'initial.json.gz')
    previous = read(INDEX/'observations.json.gz')['python']
    counts = Counter()
    gets = paths = 0
    for name,result in observations.items():
        runtime,version = name.split('-')
        assert version==result['version']
        assert set(result)==({'version','sync','async_'} if runtime=='python' else {'version','async_'})
        for mode,rows in result.items():
            if mode=='version':
                continue
            assert set(rows)==set(cases)
            for case,row in rows.items():
                test = cases[case]
                expected = dict(outcome=test['expected'],paths=test['targets'])
                if test['expected']=='accept' and 'index' in test:
                    expected['index'] = previous[test['index']][0]
                    paths += 1
                assert row==expected,(name,mode,case)
                if case.startswith(('integral-','invalid-ttl-')):
                    prior = baseline[name][mode][case]
                    if runtime=='python' and case.startswith('integral-'):
                        assert prior==dict(outcome='reject',paths=[])
                    else:
                        assert prior==row
                counts[row['outcome']] += 1
                gets += len(row['paths'])
    assert gets==1500 and paths==90
    assert counts==dict(accept=150,reject=460,lost=30,**{k:30 for k in ('307','401','404','429','503')})
    print(f'Batch snapshots: {sum(counts.values())} checked, {gets} GETs, {paths} indexed, {dict(counts)}')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    cases = scenarios()
    if len(sys.argv)==3:
        plan,work = map(Path,sys.argv[1:])
        data = collect(plan,work,cases)
        verify(data,cases)
        with (work/'observations.json.gz').open('xb') as f:
            f.write(gzip.compress(json.dumps(data,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        verify(read(HERE/'observations.json.gz'),cases)
