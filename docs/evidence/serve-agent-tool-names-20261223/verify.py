"""Verify effective function names against the native hosted agent operations."""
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
    assert len(cases) == 78
    baseline = fixtures['cases'](original=True)
    intermediate = packed('review')
    assert data['samples'] == sha256(canonical(cases)).hexdigest()
    assert intermediate['samples'] == prior['samples'] == sha256(canonical(baseline)).hexdigest()
    assert set(baseline)==set(cases)
    native = (HERE/'native.txt').read_text().splitlines()
    shared = ('spawn_agent','interrupt_agent','list_agents','send_message','followup_task','wait_agent')
    for added,actions in ((6,shared),(8,(*shared,'close_subagent','resume_subagent'))):
        for index,action in enumerate(actions,1):
            assert native.pop(0) == f'{added} multi_agent_{action} tools[{index}].function.name'
        for n in (128,129):
            assert native.pop(0) == f'{added} {n-added} {int(n==128)}'
    assert not native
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
                assert route in ('parent','child')
                submitted = sample['body']
                parent = sample['source']['request']
                source = submitted if route=='child' else parent
                assert name in (*fixtures['OK'], *fixtures['BAD'])
                custom = route=='parent' and name in ('custom','replace-function')
                conflict = name in fixtures['BAD'] or custom
                ref = baseline[key]
                assert {k:v for k,v in sample.items() if k not in ('outcome','issuedRequest')} == {
                    k:v for k,v in ref.items() if k!='outcome'}
                if custom:
                    assert parent['tool_choice']=='required' and ref['outcome']=='ok'
                    if path=='ok':
                        assert sample['issuedRequest']==dict(parent,multi_agent=dict(enabled=False))
                assert (name=='omitted') == ('multi_agent' not in source)
                if conflict:
                    assert source['multi_agent']['enabled'] is True
                assert sample['mode'] == ('resume' if path=='ok' else path)
                assert sample['outcome'] == ('invalid' if conflict else 'ok')
                for flags in ('00','01','10','11'):
                    selected = 'multi_agent' not in submitted or flags[1] == '1'
                    previous, reported, calls = old[mode][flags+'/'+key]
                    assert reported is selected
                    assert previous == (sample['expected'] if selected else 'invalid')
                    assert len(calls) == (sample['calls'] if selected else 0)
                    answer, accepted, requests = logs[mode][flags+'/'+key]
                    first = intermediate['results'][variant][mode][flags+'/'+key]
                    if custom:
                        assert first == [previous,reported,calls]
                        counts['custom_miss'] += 1
                    else:
                        assert first == [answer,accepted,requests]
                    ok = selected and not conflict
                    assert accepted is ok
                    assert answer == (sample['expected'] if ok else 'invalid')
                    assert requests == (calls if ok else [])
                    counts['answer' if ok else 'name_conflict' if selected else 'missing_selector'] += 1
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
    assert counts == dict(name_conflict=960, custom_miss=240, missing_selector=520, answer=1640, GET=10860, POST=620)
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
