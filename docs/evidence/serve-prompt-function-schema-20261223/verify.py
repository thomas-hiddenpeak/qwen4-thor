"""Verify function declarations during typed project lookup and recovery."""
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
collect.__globals__['HERE'] = HERE.parent/'serve-prompt-catalog-tools-20261223'


def packed(name):
    return json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))


def verify():
    cases = fixtures['cases']()
    prior = packed('before')
    assert len(cases) == 190 and len([c for c in cases.values() if 'issued' in c]) == 3
    assert prior['samples'] == sha256(canonical(cases)).hexdigest()
    assert set(prior['results']) == set(VERSIONS)
    extra=fixtures['boundaries']()
    review=packed('review')
    assert len(extra)==40 and not cases.keys() & extra.keys()
    assert review['samples']==sha256(canonical(extra)).hexdigest() and set(review['results'])==set(VERSIONS)
    cases.update(extra)
    original=Counter()
    data = packed('final')
    assert len(cases)==230 and sha256(canonical(cases)).hexdigest()==data['samples']
    assert set(data['results'])==set(VERSIONS)
    counts=Counter()
    for variant,logs in data['results'].items():
        assert logs['version']==variant.split('-')[1]
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert set(logs)=={'version',*modes}
        old = prior['results'][variant]
        assert set(old)==set(logs) and old['version']==logs['version']
        first=review['results'][variant]
        assert set(first)==set(logs) and first['version']==logs['version']
        for mode in modes:
            assert set(first[mode])=={flag+'/'+key for key in extra for flag in ('00','01','10','11')}
            assert set(old[mode])==set(logs[mode])-set(first[mode])
            assert len(logs[mode])==4*len(cases)
            for key,sample in cases.items():
                _,split,rule=key.split('/')
                assert split in ('parent','followup','history')
                for flags in ('00','01','10','11'):
                    if key in extra:
                        ok=not rule.startswith('long-')
                        previous,reported,calls=first[mode][flags+'/'+key]
                        assert reported is (rule not in ('true','false'))
                        original['edge_ok' if reported==ok else 'miss' if reported else 'rejected']+=1
                    else:
                        ok=rule in fixtures['SUCCESS']
                        assert ok == (rule not in fixtures['NEGATIVE'])
                        previous,reported,calls=old[mode][flags+'/'+key]
                        assert reported is True
                        original['correct' if ok else 'wrong']+=1
                    assert sample['outcome']==('ok' if ok else 'invalid')
                    assert previous==(sample['expected'] if reported else 'invalid')
                    assert len(calls)==(sample['calls'] if reported else 0)
                    expected=sample['calls'] if ok else 0
                    answer,accepted,requests=logs[mode][flags+'/'+key]
                    assert accepted is ok and len(requests)==expected, key
                    assert answer==(sample['expected'] if ok else 'invalid')
                    if ok and reported:
                        assert calls==requests
                    counts['answer' if ok else 'preflight']+=1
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
    assert original==dict(correct=2920,wrong=4680,edge_ok=640,miss=640,rejected=320)
    assert counts==dict(answer=3880,preflight=5320,GET=25280,POST=1880)
    print('Previous reader',dict(original))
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
