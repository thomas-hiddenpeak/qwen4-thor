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
fixtures = runpy.run_path(str(HERE/'search.py'))
adapter = runpy.run_path(str(fixtures['PREVIOUS']/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect_dispatch']
VERSIONS = adapter['VERSIONS']
EXTRA = ('null-status','server-missing-id','client-order','unfinished-ignored')


def check(rows, name):
    recorded = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
    snapshot = rows
    previous = name != 'expanded'
    if name == 'before':
        # The first baseline expected execution:null to default. Keep the
        # original digest. In the SDK input graph only status accepts null.
        snapshot = {k:dict(s,outcome='ok') if k.endswith('/nulls') else s for k,s in rows.items()}
    assert sha256(canonical(snapshot)).hexdigest() == recorded['samples']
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
                valid = sample['outcome'] == 'ok'
                accepted = valid and not previous
                lengths = sample['calls'] if accepted else {
                    'bad-page':2, 'wrong-input':3, 'changed-args-page':5,
                    'earlier-function':1, 'earlier-args':1}.get(rule,0)
                expected = sample.get('next',sample['expected'])
                assert sample['expected'] == dict(rev=794, start='red', end='blue')
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == (0 if previous else lengths), (sdk,mode,key)
                    assert canonical(value) == canonical(expected if given else 'invalid')
                    counts['ok' if given else 'missed' if valid else 'invalid'] += 1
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
    first = {k:s for k,s in rows.items() if not k.startswith('ok/')
             and k.split('/')[-1] not in (*EXTRA,*fixtures['TOP'])}
    second = {k:s for k,s in rows.items() if not k.startswith('ok/') and k.split('/')[-1] in EXTRA}
    assert (len(first),len(second),len(rows)) == (52,8,92)
    assert check(first,'before')[0] == dict(missed=640,invalid=1440)
    assert check(second,'supplement-before')[0] == dict(missed=320)
    counts, data = check(rows,'expanded')
    assert counts == dict(ok=1640,invalid=2040,GET=10880,POST=760)
    return rows, data


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    samples, saved = verify()
    if len(sys.argv) == 2:
        assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),samples) == saved
        print('All SDK outcomes and requests matched')
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally pass an SDK map under the project lease')
