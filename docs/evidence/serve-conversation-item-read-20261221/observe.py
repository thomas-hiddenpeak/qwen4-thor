"""Check the targeted GETs with real SDKs and in-memory transports only."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
VIEWS = HERE.parent/'serve-history-selectors-20261221'
PAGES = runpy.run_path(str(VIEWS/'verify.py'))
CASES, FIRST = runpy.run_path(str(HERE/'cases.py'))['cases']()
TAGS = PAGES['TAGS']


def collect(sdk, root):
    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', root] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', root, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=json.dumps(CASES).encode(), timeout=75))

    def subset(values, group):
        result = {}
        labels = {r['name'] for r in group}
        for tag, info in values.items():
            rows = {k:{name:v for name,v in entries.items() if name.split('/',1)[1] in labels}
                    for k,entries in info.items() if k != 'version'}
            result[tag] = dict(version=info['version'], **rows)
        return result

    with ThreadPoolExecutor(max_workers=3) as workers:
        data = dict(zip(TAGS, workers.map(run, TAGS), strict=True))
    return subset(data, CASES[:FIRST]), subset(data, CASES[FIRST:])


def expected(row):
    if row['code'] == 0:
        return 'lost'
    if row['error']:
        return [row['code'], row['error'], None]
    return json.loads(row['raw']) if row['ok'] else 'reject'


def check(values, group):
    assert list(values) == list(TAGS)
    counts = Counter()
    for tag, info in values.items():
        modes = ('node',) if tag.startswith('node-') else ('sync','async_')
        identities = ('key',) if tag == 'python-2.8.1' else ('key','workload')
        assert info['version'] == tag.split('-')[1] and set(info) == {'version',*modes}
        for mode in modes:
            rows = info[mode]
            assert len(rows) == len(group) * len(identities)
            for auth in identities:
                for case in group:
                    key = auth+'/'+case['name']
                    query = sorted([['include[]',f] for f in case['include']])
                    path = '/gateway/v1/conversations/'+case['id']+'/items/'+case['item']
                    want = dict(trace=[['GET', path, query, '0', None]], outcome=expected(case))
                    assert rows[key] == want, (tag,mode,key,rows[key],want)
                    outcome = want['outcome']
                    counts['item' if isinstance(outcome,dict) else 'status' if isinstance(outcome,list) else outcome] += 1
    assert sum(counts.values()) == 18*len(group)
    print(sum(counts.values()), dict(counts))


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--save', type=Path)
    parser.add_argument('--pages', action='store_true')
    args = parser.parse_args()
    if args.sdk:
        assert args.source
        sdk = json.loads(args.sdk.read_bytes())
        current = collect(sdk, args.source)
    records = []
    for i,name in enumerate(('observed','controls')):
        output = name+'.json.gz'
        if args.save:
            with (args.save/output).open('xb') as stream:
                stream.write(gzip.compress(json.dumps(current[i],separators=(',',':')).encode(),mtime=0))
        data = json.load(gzip.open((args.save or HERE)/output))
        if args.sdk:
            assert current[i] == data
        records.append(data)
    assert FIRST == 18 and len(CASES) == 319
    check(records[0], CASES[:FIRST])
    check(records[1], CASES[FIRST:])
    if args.pages:
        prior = json.load(gzip.open(VIEWS/'observed.json.gz'))
        assert PAGES['collect'](sdk,args.source) == prior['after']
        print('3888 selector transfers unchanged')
        assert PAGES['regress'](sdk,args.source) == prior['regression']
        print('5184 existing page observations unchanged')


if __name__ == '__main__':
    run()
