"""Verify recorded screenshot, response, and cursor outcomes offline."""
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


def check():
    readback()
    tags = V['TAGS']
    assert set(tags)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    read_trace = runpy.run_path(str(HERE.parent/'serve-response-result-owners-20261221/verify.py'))['read_trace']
    cases = CASES['cases']()
    assert len(cases)==1344 and sum(c['beta'] for c in cases.values())==672
    data = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    first = json.loads(gzip.decompress((HERE/'first-observed.json.gz').read_bytes()))
    prior = json.loads((HERE/'first-readback.json').read_bytes())
    assert prior['final_archive_sha256']=='201e9d890548c7eeffe2e8b9b586e894b9e5872a58b44461b8127860074f7fa5'
    assert prior['previous_archive_sha256']==json.loads((HERE/'readback.json').read_bytes())['previous_archive_sha256']
    assert set(data)==set(first)=={'old','new'} and first['old']==data['old']
    revised = Counter()
    changes = Counter()
    for phase, readers in data.items():
        assert set(readers)==set(tags)
        count = Counter()
        for tag, reader in readers.items():
            modes = ('sync','asynchronous') if tag.startswith('python-') else ('node',)
            assert reader.keys()=={'tag',*modes} and reader['tag']==tag
            for mode in modes:
                results = reader[mode]
                assert results.keys()==cases.keys()
                for name,case in cases.items():
                    observed = results[name]
                    expected = read_trace(name,case,phase)
                    assert observed==expected,(phase,tag,mode,name,observed,expected)
                    count[observed[1]] += 1
                    before = data['old'][tag][mode][name]
                    initial = first['new'][tag][mode][name]
                    assert initial==(before if '/safety-' in name else data['new'][tag][mode][name])
                    if phase=='new' and observed!=initial:
                        revised[initial[1]] += 1
                    if observed != before:
                        assert observed[1]=='rejected' and observed[0]==before[0]
                        changes[before[1]] += 1
        assert count == (dict(tool=2760,answer=920,failed=3360,incomplete=3360,cancelled=1120,rejected=1920)
                         if phase=='old' else dict(tool=960,answer=320,failed=960,incomplete=960,
                                                   cancelled=320,rejected=9920))
        print(phase,dict(count))
    assert changes==dict(tool=1800,answer=600,failed=2400,incomplete=2400,cancelled=800)
    assert revised==dict(tool=960,answer=320,failed=960,incomplete=960,cancelled=320)
    print('review correction',dict(revised))
    print('newly rejected',dict(changes))


if __name__=='__main__':
    check()
