"""Verify client and server searches split across a registered prompt and its invocation."""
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


def verify_previous_searches():
    # The older fixture inserted a developer message while synchronous
    # calls were pending. Preserve that observation independently.
    suite = runpy.run_path(str(HERE.parent/'serve-prompt-search-20261223'/'verify.py'))
    original = suite['fixtures']['cases']()
    stops = json.loads((HERE/'preflight.json').read_bytes())
    assert len(original) == 92
    allowed, pending = {}, set()
    for name,row in original.items():
        prompt = row['fv']['definition']['request']['input']
        page = [item for p in row['pages'] for item in p['data']][len(row['before']['items'])]
        assert page['role'] == prompt[0]['role'] == 'developer'
        page['role'] = prompt[0]['role'] = 'user'
        if len(prompt) == 1:
            allowed[name] = row
        else:
            assert [x.get('type') for x in prompt[1:]] == ['tool_search_call','tool_search_output']
            pending.add(name)
    for version in ('baseline','candidate'):
        for prefix,keys in [('old',set(original)), ('tail',pending)]:
            failures = stops[prefix+'-'+version]
            assert set(failures) == keys and all(v and v!='ok' for v in failures.values())
    assert len(allowed)==77 and len(pending)==15
    check = suite['check']
    check.__globals__['HERE'] = HERE
    counts,_ = check(allowed,'expanded')
    assert counts['ok']==1400 and counts['invalid']==1680
    assert sha256((HERE/'expanded.json.gz').read_bytes()).hexdigest()==(
        '3deb37e30bdb664d84247f475639fe1b31325067f166e47564719311e573b5d0')


def verify():
    verify_previous_searches()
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
    print('Old reader rejected 240 valid split histories before I/O')
    cases = fixtures['cases']()
    data = packed('final')
    assert len(cases)==99 and sha256(canonical(cases)).hexdigest()==data['samples']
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
                assert split in ('client','server','reference')
                for flags in ('00','01','10','11'):
                    ok=rule=='success'
                    conflict=rule.endswith('page')
                    expected=sample['calls'] if ok else sample['failure_at'] if conflict else 0
                    answer,accepted,requests=logs[mode][flags+'/'+key]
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
    assert counts==dict(answer=360,page=720,preflight=2880,GET=3960,POST=360)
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
