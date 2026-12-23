"""Verify registered client declarations and project-title selection before and after overrides."""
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
collect.__globals__['HERE'] = HERE


def packed(name):
    return json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))


def verify():
    cases = fixtures['cases']()
    prior = fixtures['cases'](issued=False)
    resumes = {key: row for key, row in cases.items() if 'issued' in row}
    assert len(resumes) == 4 and len(prior) == 182
    assert {key for key in cases if cases[key] != prior[key]} == set(resumes)
    old = packed('before')
    counts = Counter()
    for sample, record in ((prior, old), (resumes, packed('before-resume'))):
        assert record['samples'] == sha256(canonical(sample)).hexdigest()
        assert set(record['results']) == set(VERSIONS)
        for variant, logs in record['results'].items():
            modes = ['node'] if variant.startswith('node-') else ['sync', 'async_']
            assert set(logs) == {'version', *modes} and logs['version'] == variant.split('-')[1]
            for mode in modes:
                assert set(logs[mode]) == {flag+'/'+key for flag in ('00','01','10','11') for key in sample}
                for key,(answer,accepted,requests) in logs[mode].items():
                    rule = key.split('/')[-1]
                    row = sample[key[3:]]
                    passed = rule != 'superseded'
                    assert accepted is passed and answer == (row['expected'] if passed else 'invalid')
                    assert len(requests) == (row['calls'] if passed else 0)
                    if record is old:
                        counts['correct' if rule in fixtures['SUCCESS'] else 'wrong' if passed else 'invalid'] += 1
                    else:
                        assert [answer,accepted,requests] == old['results'][variant][mode][key]
                        counts['changed'] += 1
    assert counts == dict(correct=3120, wrong=4000, invalid=160, changed=160)
    print('Previous reader',dict(counts))
    data = packed('final')
    assert len(cases)==182 and sha256(canonical(cases)).hexdigest()==data['samples']
    assert set(data['results'])==set(VERSIONS)
    counts=Counter()
    for variant,logs in data['results'].items():
        assert logs['version']==variant.split('-')[1]
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert set(logs)=={'version',*modes}
        for mode in modes:
            assert len(logs[mode])==4*len(cases)
            for key,sample in cases.items():
                _,split,rule=key.split('/')
                assert split in ('function','custom')
                for flags in ('00','01','10','11'):
                    ok=rule in fixtures['SUCCESS']
                    expected=sample['calls'] if ok else 0
                    answer,accepted,requests=logs[mode][flags+'/'+key]
                    assert accepted is ok and len(requests)==expected, key
                    assert answer==(sample['expected'] if ok else 'invalid')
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
    assert counts==dict(answer=3120,preflight=4160,GET=20400,POST=1440)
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
