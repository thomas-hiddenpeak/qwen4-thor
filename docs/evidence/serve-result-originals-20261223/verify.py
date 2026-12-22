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
fixtures = runpy.run_path(str(HERE/'targets.py'))
adapter = runpy.run_path(str(fixtures['PREVIOUS'].parent/'serve-prompt-references-20261223'/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect']
VERSIONS = adapter['VERSIONS']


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
                accepted = valid and (not previous or rule == 'explicit')
                missed_child = (name == 'program-old' and sample['mode']=='key'
                                and rule in ('child','null'))
                if name=='media-old' or missed_child:
                    accepted = False
                lengths = 0
                if accepted:
                    lengths = sample['calls']
                elif missed_child:
                    lengths = 1
                elif name=='program-new' and rule=='page':
                    lengths = 2
                elif rule in fixtures['PAGES']:
                    lengths = 6 if stage == 'later' else 3
                elif name == 'trial' and rule in ('margin','retained-only'):
                    lengths = 7  # before checking a submitted original locally
                expected = sample.get('next',sample['expected'])
                assert sample['expected'] == dict(rev=794, start='red', end='blue')
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == lengths, (sdk,mode,key,len(requests),lengths)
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
    first = fixtures['cases'](initial=True)
    trial = {k:s for k,s in first.items() if k.startswith('get/')}
    baseline = {k:s for k,s in trial.items() if s['outcome']=='ok'}
    rows = fixtures['cases']()
    assert (len(baseline),len(trial),len(rows)) == (37,123,304)
    assert check(baseline,'before')[0] == dict(ok=120,missed=1360,GET=840)
    assert check(trial,'trial')[0] == dict(ok=1480,invalid=3440,GET=13560)
    counts, data = check(rows,'final')
    assert counts == dict(ok=4440,invalid=7720,GET=36920,POST=2080)
    media = runpy.run_path(str(HERE/'media.py'))['cases']()
    assert len(media) == 24
    assert check(media,'media-old')[0] == dict(missed=480,invalid=480)
    counts, results = check(media,'media-new')
    assert counts == dict(ok=480,invalid=480,GET=3360)
    program = runpy.run_path(str(HERE/'program.py'))['cases']
    first = program(initial=True)
    children = program()
    assert (len(first),len(children)) == (14,18)
    assert check(first,'program-old')[0] == dict(ok=160,missed=80,invalid=320,GET=280,POST=120)
    counts, saved = check(children,'program-new')
    assert counts == dict(ok=360,invalid=360,GET=800,POST=160)
    return [(rows,data),(media,results),(children,saved)]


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
