"""Verify recorded interrupted receipts and cursor outcomes offline."""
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
    assert len(cases)==3104 and sum(c['beta'] for c in cases.values())==1552
    data = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    assert set(data)=={'old','new'}
    review = json.loads(gzip.decompress((HERE/'first-review.json.gz').read_bytes()))
    assert review['old']==review['new'] and set(review['old'])==set(tags)
    assert json.loads((HERE/'first-readback.json').read_bytes())['final_archive_sha256']=='661ece65b7910ea89a41a462b3e6b72d3975a920df55444a5da84d1c37935b36'
    second = json.loads(gzip.decompress((HERE/'second-review.json.gz').read_bytes()))
    assert second['old']==second['new'] and set(second['old'])==set(tags)
    assert json.loads((HERE/'second-readback.json').read_bytes())['final_archive_sha256']=='933ffc5fdf9fbf6c8068b72e0c19357928895784fd565a5338ac3ac051ea0ffb'
    third = json.loads(gzip.decompress((HERE/'third-review.json.gz').read_bytes()))
    assert third['old']==third['new'] and set(third['old'])==set(tags)
    assert json.loads((HERE/'third-readback.json').read_bytes())['final_archive_sha256']=='e43dbb08b1ccaae25935383f05776f54d29d96766c461eb43c4ee90d383a62ee'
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
                initial = review['new'][tag][mode]
                assert len(initial)==112
                assert initial=={k:v for k,v in data['old'][tag][mode].items() if '/review-' in k}
                extra = second['new'][tag][mode]
                assert len(extra)==96
                assert extra=={k:v for k,v in data['old'][tag][mode].items() if '/partial-' in k}
                aliases = third['new'][tag][mode]
                assert len(aliases)==96
                assert aliases=={k:v for k,v in data['old'][tag][mode].items() if '/alias-' in k}
                for name,case in cases.items():
                    observed = results[name]
                    expected = read_trace(name,case,phase)
                    assert observed==expected,(phase,tag,mode,name,observed,expected)
                    count[observed[1]] += 1
                    before = data['old'][tag][mode][name]
                    if before!=observed:
                        assert observed[1]=='rejected' and observed[0]==before[0]
                        assert not observed[2] and (observed[3] is None or observed[3]<case['last'])
                        changes[name.split('/')[1].split('-')[0]] += 1
        assert count==(dict(failed=13120,incomplete=13120,cancelled=4800) if phase=='old'
                       else dict(failed=4400,incomplete=4400,cancelled=1680,rejected=20560))
        print(phase,dict(count))
    assert changes==dict(function=5600,action=10080,approved=1680,denied=1680,review=560,partial=480,alias=480)
    print('newly rejected',dict(changes))


if __name__=='__main__':
    check()
