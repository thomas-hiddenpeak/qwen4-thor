"""Record SDK outcomes for the candidate or an unpacked reader."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys


def collect(folder, root, sdk, cases):
    data = json.dumps(cases, sort_keys=True).encode()
    def worker(pair):
        name, where = pair
        if name.startswith('python-'):
            cmd = [where, '-IB', folder/'client.py', root]
        else:
            cmd = ['node', folder/'client.mjs', root, where]
        got = json.loads(subprocess.check_output(cmd, input=data, timeout=100))
        assert name.split('-')[1] == got['version']
        return name, got
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(worker, sorted(sdk.items())))


if __name__ == '__main__':
    here = Path(__file__).resolve().parent
    root, evidence, sdk, dest = map(Path, sys.argv[1:])
    samples = runpy.run_path(str(here/'cases.py'))['cases'](evidence)
    results = collect(here, root.resolve(), json.loads(sdk.read_bytes()), samples)
    dest.write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
    counts = Counter()
    for name, batch in results.items():
        for mode, logs in batch.items():
            if mode == 'version':
                continue
            for key,(outcome,position,done,requests) in logs.items():
                label = key.split('/')[0]
                ok = samples[label]['answer']
                counts[(ok, outcome, len(requests))] += 1
    print(len(samples), sum(counts.values()))
    for k,n in counts.most_common(16):
        print(k, n)
