"""Verify separate public and sealed histories across six SDK versions."""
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
    prior, data = packed('before'), packed('after')
    baseline = fixtures['cases'](baseline=True)
    assert len(cases) == 85 and len(baseline) == 70
    for key, sample in baseline.items():
        assert {k:v for k,v in cases[key].items() if k!='private'} == sample
    assert prior['samples'] == sha256(canonical(baseline)).hexdigest()
    assert data['samples'] == sha256(canonical(cases)).hexdigest()
    assert set(prior['results']) == set(data['results']) == set(VERSIONS)
    counts = Counter()
    for variant, logs in data['results'].items():
        modes = ['node'] if variant.startswith('node-') else ['sync', 'async_']
        old = prior['results'][variant]
        assert old['version'] == logs['version'] == variant.split('-')[1]
        assert set(logs) == set(old) == {'version', *modes}
        for mode in modes:
            assert len(logs[mode]) == 4 * len(cases)
            assert len(old[mode]) == 4 * len(baseline)
            for key, sample in cases.items():
                path, route, name = key.split('/')
                ok = name in ('valid','implicit')
                assert sample['outcome'] == ('ok' if ok else 'invalid')
                assert sample['mode'] == ('resume' if path=='ok' else path)
                seal = sample['source']['history']['sealed_prefix']
                if ok:
                    assert not any(item['id']=='private' for item in sample['before']['items'])
                    kept = sample['private']['items']
                    i = int(route=='inherited-reasoning')
                    assert kept[i]['encrypted_content'] == seal['encrypted_content']
                    if 'reasoning' in route:
                        assert sample['before']['items'][i]['encrypted_content'] is None
                    assert ('call_id' not in sample['body']['input'][-1]) is (name=='implicit')
                for flags in ('00','01','10','11'):
                    if key in baseline:
                        previous, reported, calls = old[mode][flags+'/'+key]
                        extra = name=='injected' and not (route=='inherited-reasoning' and mode=='node')
                        assert reported is extra
                        assert previous == (sample['expected'] if extra else 'invalid')
                        assert len(calls) == (sample['calls'] if extra else 0)
                        counts['prior_extra'] += int(extra)
                        counts['prior_miss'] += int(ok and not reported)
                    answer, accepted, requests = logs[mode][flags+'/'+key]
                    assert accepted is ok
                    assert answer == (sample['expected'] if ok else 'invalid')
                    assert len(requests) == (sample['calls'] if ok else 2 if name=='page' else 0)
                    counts['answer' if ok else 'page' if name=='page' else 'preflight'] += 1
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
    assert counts == dict(prior_extra=384, prior_miss=800, answer=1200, preflight=1600, page=600, GET=9240, POST=600)
    print('SDK replay', dict(counts))
    return [(cases, data)]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    groups=verify()
    if len(sys.argv)==2:
        for samples,expected in groups:
            assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples)==expected
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path map under a lease')
