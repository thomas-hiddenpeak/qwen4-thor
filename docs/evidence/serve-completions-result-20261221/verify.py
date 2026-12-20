"""Verify the wire observations. Use --sdk to rerun without a network."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
cases = runpy.run_path(str(HERE/'cases.py'))['cases']
CASES = {tag:cases(tag) for tag in TAGS}


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


def collect(sdk):
    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=json.dumps(CASES[tag]).encode(), timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    assert set(data) == set(TAGS)
    with (HERE.parent/'serve-conversation-pages-20261220/sdk.csv').open() as table:
        sdk = {(r['sdk'], r['target']) for r in csv.DictReader(table)
               if r['method'] == 'POST' and r['single_attempt_only'] == 'yes'}
    paths = {(tag, '/v1/completions') for tag in TAGS}
    assert len(paths) == 6 and paths <= sdk
    compare = json.loads((HERE/'comparison.json').read_bytes())
    ok = {'n':6, 'usage':True}
    assert compare['old']['native'] == compare['now']['native'] == compare['now']['marker-text'] == ok
    assert compare['old']['missing-choice'] == {'n':5, 'usage':True}
    assert compare['old']['missing-usage'] == {'n':6, 'usage':False}
    assert compare['old']['short-done'] == ok and isinstance(compare['old']['marker-text'], str)
    for name in ('missing-choice', 'missing-usage', 'short-done', 'marker-only-in-text'):
        assert isinstance(compare['now'][name], str)
    initial = json.load(gzip.open(HERE/'first-review.json.gz'))
    assert set(initial) == set(TAGS)
    totals, reviewed = Counter(), Counter()
    for tag, record in data.items():
        language, version = tag.split('-')
        assert record['version'] == version
        for entry in (['sync', 'async_'] if language == 'python' else ['node']):
            actual, seen = record[entry], set()
            before = initial[tag][entry]
            assert initial[tag]['version'] == version and len(before) == (20 if version == '2.8.1' else 40)
            for auth in (['key'] if version == '2.8.1' else ['key', 'workload']):
                for row in CASES[tag]:
                    name = auth+'/'+row['name']
                    seen.add(name)
                    trace = [] if row['want'] == 'blocked' else [['POST', '/gateway/v1/completions', [], '0', None]]
                    want = dict(trace=trace, outcome=row['want'])
                    if row['name'].startswith('review-'):
                        assert before[name] == dict(trace=trace, outcome='accepted')
                        reviewed[row['want']] += 1
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals['control' if row['control'] else row['want']] += 1
            assert seen == set(actual)
    print(len(paths), 'SDK routes,', totals.total(), 'observations', dict(totals))
    assert (totals['control'], totals['accepted'], totals['reject']) == (36, 198, 900)
    assert reviewed == dict(accepted=72, reject=288)
    assert totals['blocked'] == 36
    assert all(totals[v] == 18 for v in ('307', '401', '429', '503', 'lost'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-decision-results-20261221/helpers.json').read_bytes())
    hashes = dict(previous=previous['current'], current=identities(SOURCE))
    assert hashes == json.loads((HERE/'helpers.json').read_bytes())
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()))
        if args.output:
            with args.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        verify(data)
        if not args.output:
            assert data == json.load(gzip.open(target))
    else:
        verify(json.load(gzip.open(target)))
