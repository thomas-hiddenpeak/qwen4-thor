"""Verify public MCP declarations and reviewed approvals through registered continuations."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
fixtures = runpy.run_path(str(HERE/'cases.py'))
adapter = runpy.run_path(str(HERE.parent/'serve-prompt-references-20261223'/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect']
VERSIONS = adapter['VERSIONS']
collect.__globals__['HERE'] = HERE.parent/'serve-registered-program-20261223'


def packed(name):
    return json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))


def verify():
    prior = fixtures['cases'](extended=False)
    old = packed('before')
    assert len(prior) == 8 and old['samples'] == sha256(canonical(prior)).hexdigest()
    assert set(old['results']) == set(VERSIONS)
    for version, runs in old['results'].items():
        modes = ['node'] if version.startswith('node-') else ['sync', 'async_']
        assert set(runs) == {'version', *modes}
        assert runs['version'] == version.split('-')[1]
        for mode in modes:
            assert runs[mode] == {flag+'/'+name: ['invalid', False, []]
                                  for flag in ('00', '01', '10', '11') for name in prior}
    print('Old reader rejected 320 valid public MCP histories before I/O')
    cases = fixtures['cases']()
    # The first review caught both incorrect acceptance and false refusals.
    # Retain those results separately from the corrected before/after run.
    trial = packed('first-review')
    subset = {k:v for k,v in cases.items() if k.startswith('get/') and
              k.split('/')[-1] in (fixtures['SUCCESS'] | {'choice','wrong-choice','session-never','activation-denied'})}
    assert len(subset) == 20 and trial['samples'] == sha256(canonical(subset)).hexdigest()
    assert set(trial['results']) == set(VERSIONS)
    for version, runs in trial['results'].items():
        for mode in (['node'] if version.startswith('node-') else ['sync','async_']):
            assert len(runs[mode]) == 4*len(subset)
            for key,(answer,accepted,requests) in runs[mode].items():
                _,split,rule=key[3:].split('/')
                sample=subset[key[3:]]
                wrong=rule in ('choice','wrong-choice','session-never','empty','empty-null','shadow')
                expected=(sample['outcome']=='ok') != wrong
                assert accepted is expected and answer==(sample['expected'] if expected else 'invalid')
                assert len(requests)==(sample['calls'] if expected else 0)
    data = packed('final')
    assert len(cases)==184 and sha256(canonical(cases)).hexdigest()==data['samples']
    assert set(data['results'])==set(VERSIONS)
    review = packed('second-review')
    assert review['samples'] == data['samples'] and set(review['results']) == set(VERSIONS)
    changed = 0
    counts=Counter()
    for variant,logs in data['results'].items():
        assert logs['version']==variant.split('-')[1]
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert set(logs)=={'version',*modes}
        for mode in modes:
            initial = review['results'][variant][mode]
            assert initial.keys() == logs[mode].keys()
            assert len(logs[mode])==4*len(cases)
            for key,sample in cases.items():
                _,split,rule=key.split('/')
                assert split in ('parent','followup','additional','reference')
                for flags in ('00','01','10','11'):
                    ok=rule in fixtures['SUCCESS']
                    conflict=rule.endswith('page')
                    expected=sample['calls'] if ok else sample['failure_at'] if conflict else 0
                    answer,accepted,requests=logs[mode][flags+'/'+key]
                    before = initial[flags+'/'+key]
                    if rule == 'session-deferred':
                        assert before[0] == sample['expected'] and before[1] is True
                        assert len(before[2]) == sample['calls']
                        changed += 1
                    else:
                        assert before == [answer,accepted,requests]
                    assert accepted is ok and len(requests)==expected
                    assert answer==(sample['expected'] if ok else 'invalid')
                    counts['answer' if ok else 'page' if conflict else 'preflight']+=1
                    for i,(method,url,header) in enumerate(requests):
                        uri=urlsplit(url)
                        assert not (uri.scheme or uri.netloc or uri.fragment)
                        assert header==('responses_multi_agent=v1' if flags[1]=='1' else None)
                        path='/v1/responses/'+sample['rid']
                        query={'beta':'true'} if flags[0]=='1' else {}
                        replay=not i and sample['mode']=='key'
                        if replay:
                            path='/v1/responses'
                        elif i:
                            path+='/input_items'
                            query.update(order='asc',limit=str(sample['limit']))
                            if i>1:
                                query['after']=sample['pages'][i-2]['last_id']
                        elif sample['mode']=='resume':
                            query.update(stream='true',starting_after=str(sample['after']))
                        assert method==('POST' if replay else 'GET')
                        assert path==uri.path and sorted(parse_qsl(uri.query,keep_blank_values=True))==sorted(query.items())
                        counts[method]+=1
    assert changed == 80
    assert counts==dict(answer=1360,page=960,preflight=5040,GET=12840,POST=920)
    print('SDK replay',dict(counts))
    return [(cases,data)]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    groups=verify()
    if len(sys.argv)==2:
        for samples,expected in groups:
            assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples)==expected
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path map under a lease')
