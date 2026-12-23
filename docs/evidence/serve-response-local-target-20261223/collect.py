"""Run only inside the project lease with the installed SDK paths."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def collect(root, sdk):
    samples = runpy.run_path(str(HERE / 'cases.py'))['cases']()
    payload = json.dumps(samples, sort_keys=True, separators=(',', ':')).encode()

    def run(name):
        command = ([sdk[name], '-IB', HERE / 'client.py', root] if name.startswith('python-') else
                   ['node', HERE / 'client.mjs', root, sdk[name]])
        return json.loads(subprocess.check_output(command, input=payload, cwd=root, timeout=100))

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(VERSIONS, pool.map(run, VERSIONS), strict=True))
    return dict(samples=sha256(payload).hexdigest(), results=results)


if __name__ == '__main__':
    root, sdk, out = map(Path, sys.argv[1:])
    evidence = collect(root.resolve(), json.loads(sdk.read_bytes()))
    out.write_bytes(gzip.compress(json.dumps(evidence, sort_keys=True).encode(), mtime=0))
    from collections import Counter
    print(Counter((item[0][0], len(item[1])) for versions in evidence['results'].values()
                  for label, rows in versions.items() if label != 'version' for item in rows.values()))
