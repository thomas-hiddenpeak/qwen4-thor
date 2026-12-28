"""Collect per-version observations with separate processes for receipt creation and use."""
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
PROJECT = HERE.parent/'serve-response-local-target-20261223'


def collect(work, sdk):
    issuance, continuation = INPUT['cases']()
    versions = INPUT['VERSIONS']
    results = {'cases':sha256(json.dumps([issuance, continuation], sort_keys=True).encode()).hexdigest()}

    def run(job):
        side, version, rows, tokens = job
        root = work/'reader'/side
        command = ([sdk[version], '-IB', HERE/'read.py', root] if version.startswith('python-')
                   else ['node', HERE/'read.mjs', root, sdk[version]])
        data = json.dumps([rows, tokens]).encode()
        raw = subprocess.check_output(command, input=data, cwd=root, timeout=120)
        observed = json.loads(raw)
        assert observed.pop('tag') == version
        return version, observed

    with ThreadPoolExecutor(3) as pool:
        for side in ('old','new'):
            issue = dict(pool.map(run, [(side, v, issuance, None) for v in versions]))

            def other(version):
                if side == 'old':
                    return None
                # Use an independently running issuer from the other language.
                source = issue['node-7.47.0']['node'] if version.startswith('python-') else issue['python-3.55.1']['sync']
                return {k:v[1] for k,v in source.items()}

            follow = dict(pool.map(run, [(side, v, continuation, other(v)) for v in versions]))
            results[side] = dict(issue=issue, follow=follow)
            print(side, 'SDK polling and handoff complete', flush=True)

    raw = json.dumps(results, sort_keys=True).encode()
    (work/'observations.json.gz').write_bytes(gzip.compress(raw, mtime=0))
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
