"""Verify the submitted operation's multi-agent selector across six SDK versions."""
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
    assert len(cases) == 67
    digest = sha256(canonical(cases)).hexdigest()
    assert data['samples'] == prior['samples'] == digest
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
                path, route, name = key.split('/')
                assert route in ('parent','child','both')
                submitted = sample['body']
                parent = sample['source']['request']
                valid = name == 'omitted' or name in fixtures['VALID']
                assert valid or name in fixtures['BAD']
                assert sample['outcome'] == ('ok' if valid else 'invalid')
                for source, target in ((submitted,'child'),(parent,'parent')):
                    explicit = name != 'omitted' and route in (target,'both')
                    assert ('multi_agent' in source) is explicit
                    if explicit:
                        value = fixtures['VALID' if valid else 'BAD'][name]
                        assert canonical(source['multi_agent']) == canonical(value)
                assert sample['mode'] == ('resume' if path=='ok' else path)
                for flags in ('00','01','10','11'):
                    # The application supplies the parent locally. Its configuration
                    # does not silently select a different operation for the child.
                    ok = valid and ('multi_agent' not in submitted or flags[1] == '1')
                    previous, reported, calls = old[mode][flags+'/'+key]
                    assert reported is True and previous == sample['expected']
                    assert len(calls) == sample['calls']
                    answer, accepted, requests = logs[mode][flags+'/'+key]
                    assert accepted is ok
                    assert answer == (sample['expected'] if ok else 'invalid')
                    assert requests == (calls if ok else [])
                    counts['answer' if ok else 'preflight'] += 1
                    if not ok:
                        counts['missing_selector' if valid else 'bad_config'] += 1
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
    assert counts == dict(bad_config=1120, missing_selector=420, answer=1140, preflight=1540, GET=7600, POST=380)
    print('SDK replay', dict(counts))
    echoes = fixtures['echoes']()
    old_echo, new_echo = packed('echo-before'), packed('echo-after')
    assert len(echoes)==18 and old_echo['samples']==new_echo['samples']==sha256(canonical(echoes)).hexdigest()
    assert set(old_echo['results']) == set(new_echo['results']) == set(VERSIONS)
    outcomes = Counter()
    for variant, logs in new_echo['results'].items():
        old = old_echo['results'][variant]
        assert set(logs)==set(old)==set(data['results'][variant])
        assert old['version']==logs['version']==variant.split('-')[1]
        for mode in set(logs)-{'version'}:
            assert len(old[mode])==len(logs[mode])==4*len(echoes)
            for key, sample in echoes.items():
                path, _, name = key.split('/')
                for flags in ('00','01','10','11'):
                    slot = flags+'/'+key
                    named = flags[1]=='1'
                    ok = named and name in ('same','literal')
                    missed = (named and not ok and variant.startswith('python-')
                              and (path!='ok' or variant=='python-2.8.1'))
                    # The same application operation without an echo supplies the
                    # exact expected sequence of requests up to a conflict.
                    calls = data['results'][variant][mode][flags+'/'+path+'/child/on'][2]
                    for version, success in ((old[mode], ok or missed),(logs[mode],ok)):
                        value, received, actual = version[slot]
                        assert received is success
                        assert value==(sample['expected'] if success else 'invalid')
                        assert actual==(calls if success else calls[:1])
                    if missed:
                        outcomes['old_miss'] += 1
                    outcomes['answer' if ok else 'echo' if named else 'preflight'] += 1
    assert outcomes==dict(old_miss=144,answer=120,echo=240,preflight=360)
    print('SDK response extras', dict(outcomes))
    return [(cases, data), (echoes, new_echo)]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    groups=verify()
    if len(sys.argv)==2:
        for samples,expected in groups:
            assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples)==expected
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path map under a lease')
