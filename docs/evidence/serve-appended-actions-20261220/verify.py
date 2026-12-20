"""Check the two reader archives against the same conversation append observations."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
CASES = runpy.run_path(str(HERE / 'cases.py'))
PRIOR = CASES['PRIOR']
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
MODES = ('old', 'old-bound', 'new', 'new-bound')


def receipts():
    a = json.loads((HERE.parent / 'serve-shell-fragments-20261220/readback.json').read_bytes())
    b = json.loads((HERE / 'readback.json').read_bytes())
    assert b['previous_archive_sha256'] == a['final_archive_sha256'] != b['final_archive_sha256']
    assert len(b['files']) == 8 and a['files'].keys() == b['files'].keys()
    changed = sorted(p for p, digest in b['files'].items() if digest != a['files'][p])
    assert changed == b['changed'] == ['tools/serve_responses/stream_client.' + ext for ext in ('d.mts', 'mjs', 'py')]
    return dict(old=a, new=b)


def collect(sdk, directory, cases):
    for name, receipt in receipts().items():
        root = directory / name
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest for p, digest in receipt['files'].items())
    payload = json.dumps(cases).encode()
    # The preceding release rejects these retained entries before contacting the SDK.
    unsupported = json.dumps(dict(cases, rows=[dict(c, posts=0) for c in cases['rows']])).encode()
    previous = json.loads(gzip.decompress((PRIOR / 'observations.json.gz').read_bytes()))
    prior_cases = runpy.run_path(str(PRIOR / 'cases.py'))['fixtures'](previous['samples'])
    legacy = json.dumps(prior_cases).encode()

    def observe(tag):
        results = {}
        for mode in MODES:
            root = directory / mode.split('-')[0]
            binding = 'bound' if mode.endswith('-bound') else 'unbound'
            command = ([sdk[tag], '-IB', PRIOR / 'targets.py', root, binding] if tag.startswith('python-')
                       else ['node', PRIOR / 'targets.mjs', root, sdk[tag], binding])
            run = subprocess.run(command, input=unsupported if mode == 'old-bound' else payload,
                                 capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(tag, mode, run.stderr[-1500:])
            by_tag = json.loads(run.stdout)
            assert list(by_tag) == [tag]
            results[mode] = by_tag[tag]
            if mode.startswith('new'):
                rerun = subprocess.run(command, input=legacy, capture_output=True, timeout=60, check=True)
                assert json.loads(rerun.stdout)[tag] == previous['sdk'][tag][binding]
        return tag, results

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(observe, TAGS))


def verify(records, cases):
    rows = cases['rows']
    assert len(rows) == len({case['name'] for case in rows}) == 160
    assert set(records) == set(TAGS)
    for tag in TAGS:
        assert set(records[tag]) == set(MODES)
        clients = ('sync', 'async') if tag.startswith('python-') else ('async',)
        for mode in MODES:
            actual, expected = records[tag][mode], []
            for client in clients:
                for case in rows:
                    posts = case['posts']
                    if mode == 'old-bound':
                        posts, valid = 0, False
                    elif mode == 'new-bound':
                        valid = case['valid']
                    elif not posts:
                        continue
                    else:
                        valid = case['visible']
                    expected.append([client, case['name'], valid, posts])
            assert len(actual) == len(expected)
            for result, wanted in zip(actual, expected):
                assert result == wanted, (tag, mode, result, wanted)
    assert sum(row['valid'] for row in rows) == 25
    assert sum(row['posts'] and not row['valid'] and row['visible'] for row in rows) == 77
    assert sum(not row['posts'] for row in rows) == 24
    print('1360 pairs without originals unchanged, 250 valid bound, 770 additional conflicts rejected, '
          '340 visible conflicts rejected, 240 invalid originals stopped locally, 6 SDKs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.directory) or (args.output and not args.sdk):
        parser.error('Supply --sdk and --directory together to collect observations')
    cases = CASES['fixtures']()
    receipts()
    archived = HERE / 'observed.json.gz'
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()), args.directory, cases)
        verify(data, cases)
        if args.output:
            with args.output.open('xb') as target:
                target.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        else:
            assert data == json.loads(gzip.decompress(archived.read_bytes()))
    else:
        verify(json.loads(gzip.decompress(archived.read_bytes())), cases)
