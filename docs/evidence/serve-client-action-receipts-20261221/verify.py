"""Verify recorded dispatch, continuation, and cursor outcomes offline."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
V = runpy.run_path(str(HERE/'collect.py'))
CASES = V['V']


def readback():
    new, old = [json.loads((path/'readback.json').read_bytes()) for path in (HERE,V['PRIOR'])]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert len(new['files']) == 8 and new['files'].keys() == old['files'].keys()
    assert sorted(f for f,v in new['files'].items() if old['files'][f]!=v) == new['changed'] == [
        'tools/serve_responses/stream_client.'+ext for ext in ('mjs','py')]
    for f,digest in new['files'].items():
        assert sha256((HERE.parents[2]/f).read_bytes()).hexdigest()==digest


TRACES = runpy.run_path(str(HERE.parent/'serve-response-result-owners-20261221/verify.py'))
read_trace, build_trace = TRACES['read_trace'], TRACES['build_trace']


def check():
    readback()
    data = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    previous = json.loads(gzip.decompress((CASES['BUILDER']/'observed.json.gz').read_bytes()))
    assert previous['new']==data['new/regression']
    cases = CASES['cases']()
    builders = CASES['builders'](cases)
    assert len(cases)==828 and len(builders)==110
    for phase in ('old','new'):
        reads, writes = data[phase+'/read'],data[phase+'/build']
        assert set(reads)==set(writes)==set(V['TAGS'])
        count = Counter()
        for tag in reads:
            modes = ('sync','asynchronous') if tag.startswith('python-') else ('node',)
            assert reads[tag].keys()=={'tag',*modes} and reads[tag]['tag']==tag
            assert writes[tag].keys()=={'version',*modes} and writes[tag]['version']==tag.split('-')[1]
            for mode in modes:
                trace = reads[tag][mode]
                assert trace.keys()==cases.keys()
                for key,case in cases.items():
                    expected = read_trace(key,case,phase)
                    assert trace[key]==expected,(phase,tag,mode,key,trace[key],expected)
                    count[expected[1]] += 1
                trace = writes[tag][mode]
                assert len(trace)==2*len(builders)
                for name,case in builders.items():
                    for beta in (False,True):
                        key = ('beta-' if beta else 'standard-')+name
                        expected = build_trace(case,phase,beta)
                        assert trace[key]==expected,(phase,tag,mode,key,trace[key],expected)
                        count[expected[0]] += 1
        assert count == (dict(tool=8280,built=2200) if phase=='old' else
                         dict(tool=2400,rejected=5880,built=640,read=780,build=780))
        print(phase,dict(count))
    print('700 existing builder observations unchanged')


if __name__=='__main__':
    check()
