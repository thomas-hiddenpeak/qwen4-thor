"""Verify original item references and inherited message pages before project recovery."""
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
    baseline = fixtures['cases'](baseline=True)
    assert len(cases) == 121 and len(baseline) == 92
    assert baseline == {k:cases[k] for k in baseline}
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
            assert len(logs[mode]) == 4 * len(cases) and len(old[mode]) == 4 * len(baseline)
            for key, sample in cases.items():
                _, route, name = key.split('/')
                ok = name in ('text','image','file')
                assert route in ('registered','template','direct','conversation','previous_response_id')
                template = route in ('registered','template')
                assert (sample['pv'] is not None) == template
                request = sample['source']['request']
                assert ('prompt' in request) == template
                history = sample['source']['history']
                referenced = route in ('registered','template','direct')
                if referenced:
                    message = history['referenced_items'][-1]
                    rows = sample['pv']['definition']['request']['input'] if route == 'template' else request['input']
                    assert rows[-1] == {'id': message['id']}
                else:
                    assert history['inherited'][route] == request[route]
                    message = history['inherited']['items'][3]
                public = sample['before']['items'][3]
                assert public['id'] == message['id']
                if name == 'image':
                    assert public['content'][-1]['image_url'] is None
                    assert bool(message['content'][-1]['image_url']) is referenced
                if name == 'masked':
                    assert referenced and message['content'][-1]['image_url'] is None
                if name == 'image-two':
                    assert all(message['content'][-1][k] for k in ('image_url','file_id'))
                if name == 'null':
                    assert message['content'] is None
                assert sample['outcome'] == ('ok' if ok else 'invalid')
                for flags in ('00', '01', '10', '11'):
                    calls = None
                    if key in baseline:
                        previous, reported, calls = old[mode][flags+'/'+key]
                        assert reported is (ok or referenced and name in ('image-two','masked','status'))
                        assert previous == (sample['expected'] if reported else 'invalid')
                        assert len(calls) == (sample['calls'] if reported else 3)
                        if not ok:
                            counts['previous_miss' if reported else 'previous_late'] += 1
                    else:
                        assert route == 'template' or (referenced and name == 'null')
                        counts['extra'] += 1
                    answer, accepted, requests = logs[mode][flags+'/'+key]
                    assert accepted is ok
                    assert answer == (sample['expected'] if ok else 'invalid')
                    assert len(requests) == (sample['calls'] if ok else 0)
                    if ok and calls is not None:
                        assert requests == calls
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
    assert counts == dict(previous_miss=480, previous_late=1760, extra=1160,
                          answer=1800, preflight=3040, GET=12000, POST=600)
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
