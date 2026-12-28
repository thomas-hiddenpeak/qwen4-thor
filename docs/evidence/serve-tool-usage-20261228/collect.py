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
DRIVER = HERE
PROJECT = HERE.parent/'serve-response-local-target-20261223'


def collect(work, sdk):
    samples = INPUT['cases']()

    def run(pair):
        side, version = pair
        root = work/'reader'/side
        python = version.startswith('python-')
        command = ([sdk[version], '-IB', DRIVER/'read.py', root] if python else
                   ['node', DRIVER/'read.mjs', root, sdk[version]])
        raw = subprocess.check_output(command, input=json.dumps(samples).encode(), cwd=root, timeout=120)
        result = json.loads(raw)
        assert result.pop('tag') == version
        return side, version, result

    results = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, version, observed in pool.map(run, [(s, v) for s in results for v in INPUT['VERSIONS']]):
            results[side][version] = observed
    results['samples'] = sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest()
    (work/'observations.json.gz').write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
    control = runpy.run_path(str(PROJECT/'collect.py'))
    check = runpy.run_path(str(HERE.parent/'serve-stream-options-20261228/project.py'))['verify']
    for name in ('reader','followup','title'):
        result = control['collect'](work/name/'new', sdk)
        check(result)
        print(name, '1440 project recovery controls matched', flush=True)
        (work/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(result, sort_keys=True).encode(), mtime=0))


if __name__ == '__main__':
    assert __debug__
    work, mapping = map(Path, sys.argv[1:])
    collect(work.resolve(), json.loads(mapping.read_bytes()))
