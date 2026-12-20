"""Recheck per-page authentication, cursor continuity and the recorded controls."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-files-retry-directives-20261217'
SOURCE = HERE.parents[2]/'tools/serve_responses'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']()
WIRE = HERE.parent/'serve-file-list-memory-20261217/wire.json.gz'


def saved(path):
    return json.load(gzip.open(path))


def identities(folder):
    return {name:hashlib.sha256((folder/name).read_bytes()).hexdigest()
            for name in ('files_client.py', 'files_client.mjs')}


def replay(env, source):
    payload = json.dumps(CASES).encode()

    def probe(tag):
        args = ([env[tag], '-IB', HERE/'probe.py', source] if tag.startswith('python-')
                else ['node', HERE/'probe.mjs', source, env[tag]])
        return json.loads(subprocess.check_output(args, input=payload, timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(probe, TAGS), strict=True))


def expected(row, mode):
    query = row['query'].copy()
    result = dict(seen=row['seen'], outcome=row['outcome'], trace=[])
    for status, raw in row['plan']:
        pairs = [[k,str(v)] for k,v in sorted(query.items())]
        result['trace'].append(['GET','/v1/files',pairs,'0'])
        if status == 401:
            break
        if status == 503:
            query['limit'] //= 2
            continue
        if mode == 'rejected' and len(result['trace']) == 2:
            break
        query['after'] = json.loads(raw)['last_id']
    return result


def verify(before, after):
    counts = Counter()
    assert len(CASES) == 27 and set(before) == set(after) == set(TAGS)
    for tag in TAGS:
        language, version = tag.split('-')
        auth = ['key'] if tag == 'python-2.8.1' else ['key','workload']
        for mode in (['sync','async_'] if language == 'python' else ['node']):
            assert before[tag]['version'] == after[tag]['version'] == version
            x, y = before[tag][mode], after[tag][mode]
            assert set(x) == set(y) == {a+'/'+r['name'] for a in auth for r in CASES}
            for name, current in y.items():
                previous = x[name]
                method, scenario = name.split('/')
                row = next(r for r in CASES if r['name'] == scenario)
                outcome = row['outcome']
                assert current == expected(row, outcome), (tag, mode, name, current)
                if previous == current:
                    counts['unchanged'] += 1
                elif outcome.startswith('denial-'):
                    assert language == 'node' and method == 'workload'
                    assert previous['seen'] == current['seen']
                    assert previous['trace'] == current['trace'] + [current['trace'][-1]]
                    assert previous['outcome'] == 'denial-'+str(len(previous['trace']))
                    counts['repeated'] += 1
                elif outcome == 'done':
                    assert language == 'python' and scenario in {'decimal','exponent','max-float','zero','zero-exp'}
                    assert previous == dict(trace=current['trace'][:2], seen=['file_a'], outcome='rejected')
                    counts['integral'] += 1
                else:
                    assert language == 'node' and scenario in {
                        'rounded','underflow','negative-tiny','max-round','scaled-rounded'}
                    assert previous == dict(trace=expected(row,'done')['trace'],
                                            seen=['file_a','file_b',''], outcome='done')
                    counts['rounded'] += 1
    assert counts == dict(unchanged=386, repeated=10, integral=70, rounded=20), counts


def check_controls(records):
    prior = saved(PRIOR/'results.json.gz')
    handlers = runpy.run_path(str(PRIOR/'cases.py'))
    assert records['complete'] == prior['complete']
    assert sum(len(c) for item in records['complete'].values() for c in item['reports'].values()) == 160
    checked = 0
    for group, generator in [('new','cases'),('boundary','boundaries')]:
        cases = handlers[generator](WIRE)
        assert records[group].keys() == prior[group].keys() == set(TAGS)
        for tag, report in records[group].items():
            old = prior[group][tag]
            assert report['version'] == old['version'] and report['reports'].keys() == old['reports'].keys()
            for mode, rows in report['reports'].items():
                original = old['reports'][mode]
                assert rows.keys() == original.keys()
                for name, row in rows.items():
                    assert row['trace'] == original[name]['trace'] and row['result'] == original[name]['result']
                    if row['result'] == 'ok':
                        assert row['elapsed'] >= cases[name]['delay']
                    else:
                        assert row['elapsed'] is None
                    checked += 1
    assert checked == 306


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--previous', type=Path)
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.previous):
        parser.error('Use --sdk and --previous together')
    hashes = json.loads((HERE/'helpers.json').read_bytes())
    assert hashes['current'] == identities(SOURCE)
    before, after = saved(HERE/'before.json.gz'), saved(HERE/'after.json.gz')
    if args.sdk:
        assert hashes['previous'] == identities(args.previous)
        env = json.loads(args.sdk.read_bytes())
        assert before == replay(env, args.previous.resolve()) and after == replay(env, SOURCE)
    verify(before, after)
    check_controls(saved(HERE/'controls.json.gz'))
    print('486 Files pairs passed, 10 extra reads removed, 20 rounded keys rejected, '
          '70 exact keys retained, 466 controls passed')
