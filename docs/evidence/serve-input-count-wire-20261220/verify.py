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
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']()


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


def collect(sdk):
    payload = json.dumps(CASES).encode()

    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    assert set(data) == set(TAGS)
    with (HERE.parent/'serve-conversation-pages-20261220/sdk.csv').open() as table:
        sdk = {(r['sdk'], r['target']) for r in csv.DictReader(table)
               if r['method'] == 'POST' and r['single_attempt_only'] == 'yes'}
    paths = {(tag, '/v1/responses/'+row['path']+('?beta=true' if row['beta'] else ''))
             for tag in TAGS for row in CASES}
    assert len(paths) == 24 and paths <= sdk
    manual = (HERE.parents[1]/'SERVE_ACCESS.md').read_text()
    section = manual.split('#### Node 读取压缩窗口')[1]
    assert (HERE/'types.mts').read_text().startswith(section.split('```typescript\n')[1].split('```')[0])
    totals = Counter()
    for tag, record in data.items():
        language, version = tag.split('-')
        assert record['version'] == version
        for entry in (['sync', 'async_'] if language == 'python' else ['node']):
            actual, seen = record[entry], set()
            for auth in (['key'] if version == '2.8.1' else ['key', 'workload']):
                for row in CASES:
                    old = row['name'].endswith('/old-options')
                    if old and entry != 'node':
                        continue
                    name = auth+'/'+row['name']
                    seen.add(name)
                    repeats = 2 if old and auth == 'workload' else 1
                    query = [['beta', 'true']] if row['beta'] else []
                    trace = [['POST', '/gateway/v1/responses/'+row['path'], query, '0', None]] * repeats
                    want = dict(trace=trace, outcome=row['want'])
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals['control' if row['control'] else row['path']] += 1
            assert seen == set(actual)
    assert totals == dict(control=116, compact=432, input_tokens=828)
    print(len(paths), 'SDK routes,', totals.total(), 'observations', dict(totals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-chatkit-session-status-20261220/helpers.json').read_bytes())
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
