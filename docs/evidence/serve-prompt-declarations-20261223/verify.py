"""Check requests and results without executing server tools."""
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
fixtures = runpy.run_path(str(HERE/'declarations.py'))
adapter = runpy.run_path(str(fixtures['PREVIOUS']/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect']
VERSIONS = adapter['VERSIONS']


def check(cases, recorded, *, previous):
    assert sha256(canonical(cases)).hexdigest() == recorded['samples']
    assert set(recorded['results']) == set(VERSIONS)
    counts = Counter()
    for name, logs in recorded['results'].items():
        assert logs['version'] == name.split('-')[1]
        modes = ['node'] if name.startswith('node') else ['sync', 'async_']
        assert set(logs) == {'version', *modes}
        for mode in modes:
            assert len(logs[mode]) == 4*len(cases)
            for key, row in cases.items():
                assert row['expected'] == dict(rev=794, start='red', end='blue')
                valid = row['outcome'] == 'ok'
                accepted = key.split('/')[-1] in ('ordinary','explicit') if previous else valid
                lengths = 0 if previous and not accepted else row['calls']
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == lengths, (name,mode,key,flags)
                    assert canonical(value) == canonical(row['expected'] if given else 'invalid')
                    counts['ok' if given else 'missed' if valid else 'invalid'] += 1
                    for i,(method,url,header) in enumerate(requests):
                        counts[method] += 1
                        uri = urlsplit(url)
                        assert not (uri.scheme or uri.netloc or uri.fragment)
                        assert header == ('responses_multi_agent=v1' if flags[1] == '1' else None)
                        path = '/v1/responses/' + row['rid']
                        query = {'beta':'true'} if flags[0] == '1' else {}
                        replay = not i and row['mode']=='key'
                        if replay:
                            path = '/v1/responses'
                        elif i:
                            path += '/input_items'
                            query.update(order='asc', limit=str(row['limit']))
                            if i>1:
                                query['after'] = row['pages'][i-2]['last_id']
                        elif row['mode']=='resume':
                            query.update(stream='true', starting_after=str(row['after']))
                        assert method == ('POST' if replay else 'GET')
                        assert path == uri.path and sorted(parse_qsl(uri.query,keep_blank_values=True)) == sorted(query.items())
    return dict(counts)


def verify():
    cases = fixtures['cases']()
    initial = {key:sample for key,sample in cases.items()
               if not key.startswith('ok/') and '/overridden-' not in key}
    assert len(initial) == 48 and len(cases) == 68
    old = json.loads(gzip.decompress((HERE/'old.json.gz').read_bytes()))
    before = check(initial,old,previous=True)
    assert before == dict(ok=160, missed=720, invalid=1040, GET=720, POST=80)
    new = json.loads(gzip.decompress((HERE/'observed.json.gz').read_bytes()))
    after = check(cases,new,previous=False)
    assert after == dict(ok=1560, invalid=1160, GET=8360, POST=640)
    print('six SDKs: before',before,'after',after)
    return cases, new


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    rows, data = verify()
    if len(sys.argv) == 2:
        assert collect(ROOT,json.loads(Path(sys.argv[1]).read_bytes()),rows) == data
        print('checkout matched all observations')
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally supply the SDK path table under the project lease')
