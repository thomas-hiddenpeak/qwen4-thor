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
fixtures = runpy.run_path(str(HERE/'history.py'))
adapter = runpy.run_path(str(fixtures['PREVIOUS']/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect_dispatch']
VERSIONS = adapter['VERSIONS']
LATE_ONLY = ('generated-replay', 'result-replay', 'replay-result-id')


def check(rows, name):
    recorded = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
    previous = name.startswith('before')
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
                stage, rule = key.split('/')[-2:]
                valid = sample['outcome'] == 'ok'
                defect = name == 'collision' and key == 'get/later/replay-item'
                ordering = name == 'boundary-old' and not valid
                accepted = valid and not previous or defect or ordering
                lengths = 0
                if accepted:
                    lengths = sample['calls']
                elif name == 'revised':
                    lengths = {'bad-page':2, 'wrong-input':3, 'changed-args-page':5,
                               'earlier-function':1, 'earlier-args':1}.get(rule,0)
                elif stage == 'parent':
                    if rule in fixtures['PAGES']:
                        lengths = 3
                elif rule in ('replay-result-id','replay-item','replay-call','old-schema'):
                    lengths = 1
                elif rule in ('wrong-output','changed-target','changed-status','result-replay'):
                    lengths = 6
                elif rule in (*fixtures['PAGES'],'generated-replay'):
                    lengths = 5
                expected = sample.get('next',sample['expected'])
                assert sample['expected'] == dict(rev=794, start='red', end='blue')
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == (0 if previous else lengths), (sdk,mode,key)
                    assert canonical(value) == canonical(expected if given else 'invalid')
                    counts['order' if ordering else 'reused' if defect else 'ok' if given else 'missed' if valid else 'invalid'] += 1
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


def preliminary(value):
    # First run omitted async on the outstanding parent and on a historical
    # call spanning a declaration. Preserve its evidence, not its eligibility.
    if isinstance(value, list):
        return [preliminary(v) for v in value]
    if isinstance(value, dict):
        return {k:preliminary(v) for k,v in value.items() if k != 'async'}
    return value


def verify():
    rows = fixtures['cases']()
    baseline = {k:s for k,s in rows.items() if k.startswith('get/') and s['outcome']=='ok'}
    first = {k:preliminary(s) for k,s in baseline.items() if not k.endswith('/past-text')}
    trial = {k:s for k,s in rows.items() if k.startswith('get/') and k.split('/')[-1] not in LATE_ONLY}
    assert (len(first),len(baseline),len(trial),len(rows)) == (31,33,102,262)
    assert check(first,'before')[0] == dict(missed=1240)
    assert check(baseline,'before-final')[0] == dict(missed=1320)
    assert check(trial,'collision')[0] == dict(ok=1320,reused=40,invalid=2720,GET=12240)
    counts, data = check(rows,'expanded')
    assert counts == dict(ok=3960,invalid=6520,GET=35280,POST=2120)
    suite = runpy.run_path(str(HERE/'boundaries.py'))
    ordered = suite['cases']()
    assert check(ordered,'boundary-old')[0] == dict(ok=240,order=400,GET=4400,POST=320)
    counts, fixed = check(ordered,'boundary-new')
    assert counts == dict(ok=240,invalid=400,GET=1640,POST=120)
    revised = suite['revised']()
    counts, search = check(revised,'revised')
    assert counts == dict(ok=1640,invalid=2040,GET=10880,POST=760)
    return [(rows,data),(ordered,fixed),(revised,search)]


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
