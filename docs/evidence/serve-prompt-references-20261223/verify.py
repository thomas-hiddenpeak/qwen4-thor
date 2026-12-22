"""Check the selector, cursor, request count and returned item or rejection."""
from collections import Counter
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
fixtures = runpy.run_path(str(HERE/'references.py'))
adapter = runpy.run_path(str(fixtures['PREVIOUS'].parent/'serve-prompt-declarations-20261223'/'verify.py'))
canonical, collect = adapter['canonical'], adapter['collect_dispatch']
VERSIONS = adapter['VERSIONS']
# Keep the previous dispatcher but use this suite's local SDK clients.
collect.__globals__['HERE'] = HERE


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
                if name == 'trial' and stage == 'later':
                    if rule == 'changed-choice':
                        valid = True  # actual write overrides template
                    if rule == 'stored-contract':
                        valid = False  # the new call no longer has its custom tool
                accepted = valid and not previous
                missed = name == 'edges-old' and rule.endswith('-decimal') and sdk.startswith('python-')
                unexpected = name == 'edges-old' and rule.endswith(('-mcp','-file'))
                accepted = accepted and not missed or unexpected
                lengths = 0
                if accepted:
                    lengths = sample['calls']
                elif rule in fixtures['PAGE']:
                    index = {'page-output':3,'page-call':2,'page-text':4}.get(rule,1)
                    if stage == 'later':
                        index += len(sample['before']['items'])
                    lengths = 2+index//sample['limit']
                elif not previous and stage == 'later':
                    if rule in ('changed-choice','new-id','new-call','shadow','spoof','stored-contract'):
                        lengths = 1
                    if rule == 'literal-result' and name in ('trial','combined'):
                        lengths = 1
                expected = sample.get('next',sample['expected'])
                assert sample['expected'] == dict(rev=794, start='red', end='blue')
                for flags in ('00','01','10','11'):
                    value, given, requests = logs[mode][flags+'/'+key]
                    assert given is accepted and len(requests) == (0 if previous else lengths), (sdk,mode,key)
                    assert canonical(value) == canonical(expected if given else 'invalid')
                    counts['unexpected' if unexpected else 'ok' if given else 'missed' if valid else 'invalid'] += 1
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


def preliminary(samples):
    # Retain the first fixture. Two labels disagreed with the actual override.
    rows = {k:deepcopy(s) for k,s in samples.items() if k.startswith('get/')
            and not k.endswith(('/inline-choice','/both-targets'))}
    rows['get/later/changed-choice']['body']['tool_choice'] = 'auto'
    for kind in ('stored-contract','literal-result'):
        s = rows['get/later/'+kind]
        data = [r for page in s['pages'] for r in page['data']]
        start = len(s['before']['items'])
        data[start+1]['tools'] = deepcopy(data[1]['tools'])
        data[start+2]['name'] = data[start+3]['name'] = 'version'
        items = s['fv']['definition']['request']['input']
        if kind == 'literal-result':
            items[1]['tools'] = deepcopy(data[1]['tools'])
            items[2]['name'] = 'version'
            s['promptItems'][0]['name'] = 'version'
        else:
            s['promptItems'] = deepcopy(data[start+1:start+4])
    return rows


def verify():
    rows = fixtures['cases']()
    baseline = {k:s for k,s in rows.items() if k.startswith('get/') and s['outcome']=='ok'}
    trial = preliminary(rows)
    first = {k:s for k,s in trial.items() if s['outcome']=='ok'}
    assert (len(first),len(trial),len(baseline),len(rows)) == (25,104,29,260)
    assert check(first,'before')[0] == dict(missed=1000)
    assert check(trial,'trial')[0] == dict(ok=1000,invalid=3160,GET=9160)
    assert check(baseline,'before-final')[0] == dict(missed=1160)
    assert check(rows,'combined')[0] == dict(ok=3480,invalid=6920,GET=28720,POST=1880)
    counts, data = check(rows,'final')
    assert counts == dict(ok=3480,invalid=6920,GET=28680,POST=1840)
    edges = runpy.run_path(str(HERE/'edges.py'))['cases']()
    assert len(edges)==16
    assert check(edges,'edges-old')[0] == dict(ok=32,missed=128,unexpected=320,invalid=160,GET=2464)
    counts, results = check(edges,'edges-new')
    assert counts == dict(ok=160,invalid=480,GET=1120)
    return [(rows,data),(edges,results)]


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
