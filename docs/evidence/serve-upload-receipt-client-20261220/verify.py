"""Verify the wire observations. Use --sdk and --old to rerun without a network."""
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
CASES = runpy.run_path(str(HERE/'cases.py'))['fixtures']()


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


def collect(sdk, old):
    payload = json.dumps(CASES).encode()

    def run(tag):
        def probe(folder):
            cmd = ([sdk[tag], '-IB', HERE/'probe.py', folder] if tag.startswith('python-')
                   else ['node', HERE/'probe.mjs', folder, sdk[tag]])
            return json.loads(subprocess.check_output(cmd, input=payload, timeout=60))
        return dict(previous=probe(old), current=probe(SOURCE))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    assert set(data) == set(TAGS)
    totals, changes = Counter(), Counter()
    for tag, pair in data.items():
        language, version = tag.split('-')
        modes = ['sync', 'async_'] if language == 'python' else ['node']
        for side in ('previous', 'current'):
            prior = side == 'previous'
            measured = pair[side]
            assert measured['version'] == version and measured['prior'] is prior
            for mode in modes:
                values = measured[mode]
                assert set(values) == {r['name'] for r in CASES if r['old'] or not prior}
                for row in CASES:
                    if prior and not row['old']:
                        continue
                    name = row['name']
                    observed, sent = values[name]
                    path = '/v1/uploads?q4t_replay_only=true' if prior else '/v1/uploads'
                    body = row['spec'] if prior else dict(row['spec'], q4t_replay_only=True)
                    expected = [] if row['result'] == 'blocked' else [['POST', path, '0', 'create', body]]
                    assert sent == expected, (tag, mode, side, name, sent)
                    if prior:
                        changes[observed, pair['current'][mode][name][0]] += 1
                    else:
                        assert observed == row['result'], (tag, mode, name, observed)
                        totals[observed] += 1
    assert changes == {('cancelled','cancelled'):60, ('cancelled','reject'):110}, changes
    assert totals == dict(pending=70, cancelled=60, expired=10, completed=60, blocked=40, reject=430,
                          lost=10, **{str(status):10 for status in (307, 308, 401, 409, 429, 500, 503)}), totals
    print('750 Upload cases, 170 old comparisons, 110 false confirmations corrected, 60 preserved')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--old', type=Path)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.old) or (args.save and not args.sdk):
        parser.error('Set --sdk and --old together to run or save')
    helpers = HERE/'helpers.json'
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-batch-wire-20261220/helpers.json').read_bytes())['current']
    hashes = dict(previous=previous, current=identities(SOURCE))
    if args.sdk:
        assert identities(args.old) == previous
        data = collect(json.loads(args.sdk.read_bytes()), args.old.resolve())
        verify(data)
        if args.save:
            with target.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
            with helpers.open('x') as out:
                print(json.dumps(hashes, indent=2), file=out)
        else:
            assert data == json.load(gzip.open(target))
    else:
        verify(json.load(gzip.open(target)))
    assert hashes == json.loads(helpers.read_bytes())
