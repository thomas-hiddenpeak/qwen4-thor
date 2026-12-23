"""Verify registered interpreter, result projection and approved project-title recovery."""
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
    assert len(prior) == 6 and old['samples'] == sha256(canonical(prior)).hexdigest()
    assert set(old['results']) == set(VERSIONS)
    for version, runs in old['results'].items():
        modes = ['node'] if version.startswith('node-') else ['sync', 'async_']
        assert set(runs) == {'version', *modes}
        assert runs['version'] == version.split('-')[1]
        for mode in modes:
            assert runs[mode] == {flag+'/'+name: ['invalid', False, []]
                                  for flag in ('00', '01', '10', '11') for name in prior}
    print('Old reader rejected 240 valid interpreter histories before I/O')
    cases = fixtures['cases']()
    probe = packed('selector-review')
    selection = {k:v for k,v in cases.items()
                 if k.split('/')[-1] in ('allowed','bad-choice','irrelevant','premature')}
    assert len(selection) == 14 and probe['samples'] == sha256(canonical(selection)).hexdigest()
    assert set(probe['results'])==set(VERSIONS)
    for variant,logs in probe['results'].items():
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert logs['version']==variant.split('-')[1] and set(logs)=={'version',*modes}
        for mode in modes:
            assert set(logs[mode])=={flag+'/'+key for flag in ('00','01','10','11') for key in selection}
            for key,(answer,accepted,requests) in logs[mode].items():
                row = selection[key[3:]]
                returned = key.split('/')[-1] in ('allowed','irrelevant')
                assert accepted is returned and answer == (row['expected'] if returned else 'invalid')
                assert len(requests) == (row['calls'] if returned else 0)
    review = packed('auto-review')
    autos = {k:v for k,v in cases.items() if k.endswith('-auto')}
    assert len(autos) == 30 and review['samples'] == sha256(canonical(autos)).hexdigest()
    assert set(review['results'])==set(VERSIONS)
    for variant,logs in review['results'].items():
        modes=['node'] if variant.startswith('node-') else ['sync','async_']
        assert logs['version']==variant.split('-')[1] and set(logs)=={'version',*modes}
        for mode in modes:
            assert set(logs[mode])=={flag+'/'+key for flag in ('00','01','10','11') for key in autos}
            for key,(answer,accepted,requests) in logs[mode].items():
                row = autos[key[3:]]
                assert accepted is True and answer == row['expected'] and len(requests)==row['calls']
    data = packed('final')
    assert len(cases)==296 and sha256(canonical(cases)).hexdigest()==data['samples']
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
                assert split in ('parent','additional','reference')
                for flags in ('00','01','10','11'):
                    ok=rule in fixtures['SUCCESS']
                    conflict=rule.endswith('page')
                    expected=sample['calls'] if ok else sample['failure_at'] if conflict else 0
                    if rule == 'bad-followup':
                        expected = 1  # first opportunity to verify the live echo
                    answer,accepted,requests=logs[mode][flags+'/'+key]
                    assert accepted is ok and len(requests)==expected
                    assert answer==(sample['expected'] if ok else 'invalid')
                    counts['answer' if ok else 'echo' if rule == 'bad-followup' else 'page' if conflict else 'preflight']+=1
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
    assert counts==dict(answer=2720,page=1680,echo=80,preflight=7360,GET=24720,POST=1840)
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
