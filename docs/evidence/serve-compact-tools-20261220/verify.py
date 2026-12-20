"""Audit typed compact-window handling against the captured SDK bodies."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2]/'tools/serve_responses'
PINS = json.loads((HERE/'files.json').read_bytes())
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']
DATA = HERE/'observations.json.gz'
TAGS = ['python-'+v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')]


def check_files(folder, which):
    for name, expected in PINS[which].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == expected, name


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def replay(versions, previous):
    check_files(previous, 'original')
    env = {k:v for k,v in os.environ.items() if not k.startswith(('OPENAI_', 'AZURE_OPENAI_'))}

    def run(tag):
        pair = {}
        for name, folder in [('old', previous), ('new', SRC)]:
            command = [versions[tag], '-IB', HERE/'probe.py', folder]
            pair[name] = json.loads(subprocess.check_output(command, timeout=45, env=env))
        return tag, pair

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(run, TAGS))


def verify(observed):
    assert set(observed) == set(TAGS)
    counts = Counter()
    for tag, pair in observed.items():
        old, new = pair['old'], pair['new']
        assert old['version'] == new['version'] == tag.split('-')[1]
        rows = list(CASES(tag))
        assert len(rows) == len(set(r['key'] for r in rows)) == 216
        for mode in ['sync', 'async_']:
            before, after = old[mode], new[mode]
            assert before.keys() == after.keys() == {r['key'] for r in rows}
            for row in rows:
                key = row['key']
                suffix = '?'+row['query'] if row['query'] else ''
                expected = [['/v1/responses/compact'+suffix, digest(row['request'])]]
                follow = dict(input=row['window']['output'], model=row['request']['model'], store=False)
                valid = ['sent', expected+[['/v1/responses', digest(follow)]]]
                rejected = ['reject', expected]
                assert before[key] in (valid, rejected), (tag, mode, key, 'prior')
                assert after[key] == (valid if row['valid'] else rejected), (tag, mode, key)
                if key.endswith('/original'):
                    assert before[key] == valid
                    counts['original'] += 1
                counts['forward' if row['valid'] else 'reject'] += 1
                if before[key] != after[key]:
                    counts['fixed_false_reject' if row['valid'] else 'fixed_false_accept'] += 1
                counts[key.split('/')[0]] += 1
    assert counts['original'] == 16 and counts['standard'] == counts['beta'] == 864
    assert counts['forward'] == 352 and counts['reject'] == 1376
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.previous) or args.save and not args.sdk:
        parser.error('Supply --sdk and --previous together for a fresh replay')
    check_files(SRC, 'current')
    if args.sdk:
        obs = replay(json.loads(args.sdk.read_bytes()), args.previous)
        if not args.save:
            assert obs == json.loads(gzip.decompress(DATA.read_bytes()))
    else:
        obs = json.loads(gzip.decompress(DATA.read_bytes()))
    print(json.dumps(verify(obs), sort_keys=True))
    if args.save:
        DATA.write_bytes(gzip.compress(json.dumps(obs, sort_keys=True, separators=(',', ':')).encode(), mtime=0))


if __name__ == '__main__':
    main()
