"""Check submitted message sources and literal content before project lookup and recovery."""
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
    prior, data = packed('before'), packed('after')
    assert len(cases) == 72
    assert prior['samples'] == data['samples'] == sha256(canonical(cases)).hexdigest()
    assert set(prior['results']) == set(data['results']) == set(VERSIONS)
    counts = Counter()
    for variant, logs in data['results'].items():
        modes = ['node'] if variant.startswith('node-') else ['sync', 'async_']
        old = prior['results'][variant]
        assert old['version'] == logs['version'] == variant.split('-')[1]
        assert set(logs) == set(old) == {'version', *modes}
        for mode in modes:
            assert len(logs[mode]) == len(old[mode]) == 4 * len(cases)
            for key, sample in cases.items():
                _, route, name = key.split('/')
                ok = name in ('text','typed','literal','image','file','retained')
                assert route in ('registered','direct')
                assert (sample['pv'] is not None) == (route == 'registered')
                assert ('prompt' in sample['source']['request']) == (route == 'registered')
                if name.startswith('image'):
                    pic = sample['source']['request']['input'][-1]['content'][-1]
                    assert (pic['image_url'] is None) == (name == 'image-none')
                    assert ('file_id' in pic) == (name == 'image-two')
                    assert sample['before']['items'][3]['content'][-1]['image_url'] is None
                assert sample['outcome'] == ('ok' if ok else 'invalid')
                for flags in ('00', '01', '10', '11'):
                    previous, reported, calls = old[mode][flags+'/'+key]
                    assert reported is (ok or name in ('image-two','image-none','null-status','null-id'))
                    assert previous == (sample['expected'] if reported else 'invalid')
                    assert len(calls) == (sample['calls'] if reported else 3)
                    answer, accepted, requests = logs[mode][flags+'/'+key]
                    assert accepted is ok
                    assert answer == (sample['expected'] if ok else 'invalid')
                    assert requests == (calls if ok else [])
                    if reported and not ok:
                        counts['previous_miss'] += 1
                    elif not ok:
                        counts['previous_late'] += 1
                    counts['answer' if ok else 'preflight'] += 1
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
    assert counts == dict(previous_miss=640, previous_late=800, answer=1440, preflight=1440, GET=9600, POST=480)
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
