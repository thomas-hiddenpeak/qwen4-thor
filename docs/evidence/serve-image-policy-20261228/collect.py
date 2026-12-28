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
DRIVER = HERE.parent/'serve-structured-dispatch-20261220'
PROJECT = HERE.parent/'serve-response-local-target-20261223'


def collect(work, sdk):
    samples = INPUT['cases']()

    def run(pair):
        side, version = pair
        root = work/'reader'/side
        python = version.startswith('python-')
        command = ([sdk[version], '-IB', DRIVER/'read.py', root] if python else
                   ['node', DRIVER/'read.mjs', root, sdk[version]])
        data = {name: dict(row) for name, row in samples.items()}
        for row in data.values():
            first = row['mode'] == 'key-json' or (row['mode'] == 'key-stream' and (row['position'] == 0 or row['invalid']))
            if side == 'new' and not row['valid'] and first:
                # Only a verified earlier frame can supply the ID on a failed lookup.
                if python:
                    row['rid'] = None
                else:
                    del row['rid']
        raw = subprocess.check_output(command, input=json.dumps(data).encode(), cwd=root, timeout=120)
        result = json.loads(raw)
        assert result.pop('tag') == version
        return side, version, result

    results = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, version, observed in pool.map(run, [(s, v) for s in results for v in INPUT['VERSIONS']]):
            results[side][version] = observed
    results['samples'] = sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    (work/'image.json.gz').write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
    control = runpy.run_path(str(PROJECT/'collect.py'))
    previous = json.loads(gzip.decompress((PROJECT/'after.json.gz').read_bytes()))
    for name in ('reader','followup','title'):
        result = control['collect'](work/name/'new', sdk)
        assert result == previous, name
        print(name, '1440 project recovery controls matched', flush=True)
        (work/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(result, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    assert __debug__
    work, mapping = map(Path, sys.argv[1:])
    collect(work.resolve(), json.loads(mapping.read_bytes()))
