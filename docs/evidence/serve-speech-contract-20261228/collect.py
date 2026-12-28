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
CONTROL = INPUT['CONTROL']
PROJECT = HERE.parent/'serve-response-local-target-20261223'


def pair(work, sdk, name, driver):
    samples = INPUT[name]()

    def run(pair):
        side, version = pair
        root = work/'reader'/side
        python = version.startswith('python-')
        command = ([sdk[version], '-IB', driver.with_suffix('.py'), root] if python else
                   ['node', driver.with_suffix('.mjs'), root, sdk[version]])
        raw = subprocess.check_output(command, input=json.dumps(samples).encode(), cwd=root, timeout=120)
        result = json.loads(raw)
        assert result.pop('tag') == version
        return side, version, result

    results = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, version, observed in pool.map(run, [(s, v) for s in results for v in INPUT['VERSIONS']]):
            results[side][version] = observed
    results['samples'] = sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    (work/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
    print(name, 'paired SDK observations collected', flush=True)


def collect(work, sdk):
    pair(work, sdk, 'recordings', HERE/'audio')
    pair(work, sdk, 'operations', CONTROL/'read')
    control = runpy.run_path(str(PROJECT/'collect.py'))
    for name in ('reader','followup','title'):
        result = control['collect'](work/name/'new', sdk)
        assert result == json.loads(gzip.decompress((CONTROL/'project.json.gz').read_bytes()))
        print(name, '1440 project recovery controls matched', flush=True)
        (work/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(result, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    assert __debug__
    work, mapping = map(Path, sys.argv[1:])
    collect(work.resolve(), json.loads(mapping.read_bytes()))
