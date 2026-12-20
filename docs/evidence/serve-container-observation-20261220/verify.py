"""Verify the wire observations. Use --sdk to rerun without a network."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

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
    assert len({row['name'] for row in CASES}) == len(CASES) == 49
    totals = Counter()
    for tag, observed in data.items():
        lang, version = tag.split('-')
        assert observed['version'] == version
        kinds = ['sync', 'async_'] if lang == 'python' else ['node']
        modes = ['key'] if version == '2.8.1' else ['key', 'workload']
        assert set(observed) == {'version', *kinds}
        for kind in kinds:
            assert set(observed[kind]) == {m+'/'+r['name'] for m in modes for r in CASES}
            for mode in modes:
                for row in CASES:
                    name = mode+'/'+row['name']
                    actual = observed[kind][name]
                    trace = []
                    for i in range(len(row['plan'])):
                        query = [['limit', '100'], ['order', 'desc']]
                        if i:
                            previous = json.loads(row['plan'][i-1][1])
                            query.insert(0, ['after', previous['data'][-1]['id']])
                        trace.append(['GET', '/v1/containers', query, '0'])
                    expected = row['expected']
                    assert actual == dict(trace=trace, outcome=expected), (tag, kind, name, actual)
                    totals[expected['state'] if isinstance(expected, dict) else expected] += 1
    assert sum(totals.values()) == 882
    print(sum(totals.values()), 'SDK outcomes, collection GET only, no retries', dict(totals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-upload-receipt-client-20261220/helpers.json').read_bytes())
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
