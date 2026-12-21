"""Revalidate the six existing POST/DELETE losses and explicit GETs in memory."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path.cwd()
EVIDENCE = ROOT/'docs/evidence'
CANCEL = 'serve-cancellation-readback-20261220'
OTHER = 'serve-read-after-loss-20261220'


def run(source, versions, target):
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    assert set(versions) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                             'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}
    for stage in (CANCEL, OTHER):
        directory = EVIDENCE/stage
        samples = runpy.run_path(str(directory/'cases.py'))['fixtures']()
        payload = json.dumps(samples).encode()

        def check(tag):
            path = versions[tag]
            command = ([path, '-IB', directory/'read.py', source] if tag.startswith('python-')
                       else ['node', directory/'read.mjs', source, path])
            p = subprocess.run(command, input=payload, capture_output=True, env=env, timeout=90)
            if p.returncode:
                raise RuntimeError(stage, tag, p.stderr[-1040:])
            return tag, json.loads(p.stdout)

        with ThreadPoolExecutor(3) as pool:
            measured = dict(pool.map(check, sorted(versions)))
        reference = json.loads(gzip.decompress((directory/'observed.json.gz').read_bytes()))
        # The Node paging experiment did not perform these explicit GETs.
        for sdk in ('node-6.34.0', 'node-7.47.0'):
            for key in ('current', 'previous'):
                reference[sdk].pop(key, None)
        raw = json.dumps(measured, sort_keys=True).encode()
        (target/(stage+'.json.gz')).write_bytes(gzip.compress(raw, mtime=0))
        assert raw == json.dumps(reference, sort_keys=True).encode(), stage
        print(stage, 10 * len(samples), 'pairs agree with retained observations', flush=True)


if __name__ == '__main__':
    run(Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_bytes()), Path(sys.argv[3]))
