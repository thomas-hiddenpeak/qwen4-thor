"""Pass an unpacked, verified client and SDK paths to the in-memory replay drivers."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
INPUT = runpy.run_path(str(HERE/'cases.py'))
DRIVER = HERE.parent/'serve-terminal-screenshots-20261222'
PROJECT = HERE.parent/'serve-response-local-target-20261223'


def collect(work, sdk, *, rerun_previous=False):
    samples = INPUT['cases']()

    def run(pair):
        side, version = pair
        root = work/'reader'/side
        python = version.startswith('python-')
        command = ([sdk[version], '-IB', DRIVER/'read.py', root] if python else
                   ['node', DRIVER/'read.mjs', root, sdk[version]])
        data = {name: dict(row) for name, row in samples.items()}
        for row in data.values():
            accepted = row['legacy_valid'] if side == 'old' else row['valid']
            # A JSON rejection cannot supply a new ID. On a keyed stream
            # only earlier committed events can establish it.
            if not accepted and (row['mode'] == 'key-json' or
                                 row['mode'] == 'key-stream' and row['where'] != 'terminal'):
                if python:
                    row['rid'] = None
                else:
                    del row['rid']
        raw = subprocess.check_output(command, input=json.dumps(data).encode(), cwd=root, timeout=120)
        result = json.loads(raw)
        assert result.pop('tag') == version
        return side, version, result

    fingerprint = sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    previous = json.loads((HERE.parent/'serve-result-media-20261228/readback.json').read_bytes())
    for name, digest in previous['files'].items():
        assert sha256((work/'reader'/'old'/name).read_bytes()).hexdigest() == digest
    # Reuse the first run's baseline only after checking both the delivered
    # file set and the cases. Refresh both sides when requested.
    first = json.loads(gzip.decompress((HERE/'first.json.gz').read_bytes()))
    assert first['samples'] == fingerprint
    results = dict(old=first['old'], new={})
    sides = ('old','new') if rerun_previous else ('new',)
    with ThreadPoolExecutor(3) as pool:
        for side, version, observed in pool.map(run, [(s, v) for s in sides for v in INPUT['VERSIONS']]):
            results[side][version] = observed
    results['samples'] = fingerprint
    (work/'media.json.gz').write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
    control = runpy.run_path(str(PROJECT/'collect.py'))
    previous = json.loads(gzip.decompress((PROJECT/'after.json.gz').read_bytes()))
    for name in ('reader','followup','title'):
        result = control['collect'](work/name/'new', sdk)
        assert result == previous, name
        print(name, '1440 project recovery controls matched', flush=True)
        (work/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(result, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    assert __debug__
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('work', type=Path)
    parser.add_argument('sdk_paths', type=Path)
    parser.add_argument('--rerun-previous', action='store_true')
    args = parser.parse_args()
    collect(args.work.resolve(), json.loads(args.sdk_paths.read_bytes()), rerun_previous=args.rerun_previous)
