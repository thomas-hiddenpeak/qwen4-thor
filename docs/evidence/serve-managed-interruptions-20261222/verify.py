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
    assert len(cases)==664 and sum(c['beta'] for c in cases.values())==332
    data = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    assert set(data)=={'old','new'}
    prior = json.loads(gzip.decompress((HERE/'first-review.json.gz').read_bytes()))
    bridge = json.loads(gzip.decompress((HERE/'second-review.json.gz').read_bytes()))
    missing = json.loads(gzip.decompress((HERE/'missing-event-agent.json.gz').read_bytes()))
    assert json.loads((HERE/'second-readback.json').read_bytes())['final_archive_sha256']==(
        '3e319fce3141e343fa9aaef0eb2bb2463aa27b064ae5e7c105bb96d988d1034d')
    assert missing['old']==missing['new']
    assert json.loads((HERE/'first-readback.json').read_bytes())['final_archive_sha256'] == (
        '71c4d0a0ac480be6e0756b53f4c9e471521375067b31e466ead74e95bee652ac')
    changes, review = Counter(), Counter()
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
                    if '/between/' in name:
                        assert observed==bridge['old'][tag][mode][name]
                        assert bridge['new'][tag][mode][name]==read_trace(name,dict(case,target='rejected'),'new')
                        # Missing the owner on the agent event fails before the follow-up GET.
                        broken = read_trace(name,dict(case,target='rejected'),'new')
                        broken[0] = [True]
                        assert missing[phase][tag][mode][name]==broken
                    elif phase=='old':
                        assert observed==prior['old'][tag][mode][name]
                    else:
                        edit = name.split('/')[2]
                        initial = prior['new'][tag][mode][name]
                        if initial != observed:
                            want = 'rejected' if edit=='deep' else case['baseline']
                            assert initial == read_trace(name,dict(case,target=want),'new')
                            review[edit] += 1
                    before = data['old'][tag][mode][name]
                    if before!=observed:
                        assert observed[1]=='rejected' and observed[0]==before[0]
                        assert not observed[2] and (observed[3] is None or observed[3]<case['last'])

                        changes[name.split('/')[2]] += 1
        assert count==(dict(failed=2640,incomplete=2640,cancelled=1360) if phase=='old'
                       else dict(failed=880,incomplete=880,cancelled=400,rejected=4480))
        print(phase,dict(count))
    assert changes == dict(target=1120,owner=560,orphan=480,open=480,duplicate=480,reverse=480,
                           disabled=280,shared=120,nested=80,**{'reversed-events':320,'later-first':80})
    assert review == dict(deep=280,disabled=280,shared=120,nested=80,**{'later-first':80})
    print('newly rejected',dict(changes),'review corrections',dict(review))


if __name__=='__main__':
    check()
