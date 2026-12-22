"""Check the selector, cursor, request count and returned item or rejection."""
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
adapter = runpy.run_path(str(fixtures['BASE'].parent/'serve-prompt-references-20261223'/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect']
VERSIONS = adapter['VERSIONS']
collect.__globals__['HERE'] = HERE


def prediction(sample, rule, old):
    if old:
        return 'invalid', False, 0
    if rule in ('page','http-page','legacy-page-duplicate'):
        return 'invalid', False, sample['failure_at']
    if rule in ('parent','follow','reference','legacy','live-parent','live-reference','one-error','one-output','http-old','http-original','calling','prefix'):
        return 'answer', True, sample['calls']
    assert rule in ('bad-id','decision','alias','target','active','hidden-active','pending','directory',
                    'arguments','missing-review','changed-review','changed-call','legacy-unsealed','legacy-duplicate',
                    'legacy-definition','denied-calling','changed-name','changed-fragment')
    return 'invalid', False, 0


def check(rows, name):
    recorded = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
    previous = name if name != 'final' else None
    assert sha256(canonical(rows)).hexdigest() == recorded['samples']
    assert set(recorded['results']) == set(VERSIONS)
    counts = Counter()
    for sdk, logs in recorded['results'].items():
        assert logs['version'] == sdk.split('-')[1]
        modes = ['node'] if sdk.startswith('node') else ['sync','async_']
        assert set(logs) == {'version', *modes}
        for mode in modes:
            assert len(logs[mode]) == 4*len(rows)
            for key, sample in rows.items():
                rule = key.split('/')[-1]
                code, accepted, lengths = prediction(sample, rule, previous)
                expected = sample['expected'] if code=='answer' else None if code=='refusal' else code
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == lengths, (sdk,mode,key,len(requests),lengths)
                    assert canonical(value) == canonical(expected)
                    counts[code] += 1
                    for i,(method,url,header) in enumerate(requests):
                        counts[method] += 1
                        uri = urlsplit(url)
                        assert not (uri.scheme or uri.netloc or uri.fragment)
                        assert header == ('responses_multi_agent=v1' if flags[1]=='1' else None)
                        path = '/v1/responses/' + sample['rid']
                        query = {'beta':'true'} if flags[0]=='1' else {}
                        replay = not i and sample['mode']=='key'
                        if replay:
                            path = '/v1/responses'
                        elif i:
                            path += '/input_items'
                            query.update(order='asc',limit=str(sample['limit']))
                            if i>1:
                                query['after'] = sample['pages'][i-2]['last_id']
                        elif sample['mode']=='resume':
                            query.update(stream='true',starting_after=str(sample['after']))
                        assert method == ('POST' if replay else 'GET')
                        assert path == uri.path and sorted(parse_qsl(uri.query,keep_blank_values=True)) == sorted(query.items())
    print(name,dict(counts))
    return dict(counts), recorded


def verify():
    rows = fixtures['cases']()
    baseline = fixtures['cases'](extended=False)
    assert (len(baseline),len(rows)) == (30,147)
    assert all(rows[k]==item for k,item in baseline.items())
    assert {k.split('/')[1] for k in rows} == {'catalog','proposal','receipt','sealed','denied'}
    records = json.loads((HERE.parent/'serve-followup-structured-20261222'/'records.json').read_bytes())
    current = records['current']['record']
    assert records['older']['record']['source']['sha256'] != current['source']['sha256']
    for key, s in rows.items():
        mode, family, change = key.split('/')
        if change in ('page','http-page','legacy-page-duplicate'):
            index = len(s['before']['items'])+(2 if change!='page' else int(family in ('sealed','denied')))
            assert s['failure_at']==2+index//s['limit']
        assert s['record'] == current
        assert s['expected'] == dict(title=current['source']['text'].splitlines()[0].removeprefix('1: # '),
                                     citation='[docs/MODEL.md:L1-L3]')
    assert check(baseline,'before')[0] == dict(invalid=1200)
    counts, data = check(rows,'final')
    assert counts == dict(answer=2880,invalid=3000,GET=21880,POST=1240)
    for name,prior in [('before','completed'),('after','invalid')]:
        assert (HERE/(name+'-guard.txt')).read_text().splitlines()==[
            f'{kind} earlier {prior}' if early else f'{kind} current completed'
            for client in ('python','node') for kind in ('direct','reference') for early in (True,False)]
    return [(rows,data)]


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    groups = verify()
    if len(sys.argv) == 2:
        for samples, saved in groups:
            assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples) == saved
        print('All SDK outcomes and requests matched')
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass an SDK map under the project lease')
