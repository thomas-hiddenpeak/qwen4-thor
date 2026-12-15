"""Reproduce six local SDK runs with a supplied SDK map, reader directory, variant and output path."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from scenarios import rows


def run(plan, readers, variant, output):
    assert variant in ('before', 'after')
    payload = json.dumps(rows()).encode()

    def call(pair):
        name, sdk = pair
        cmd = ([sdk, '-IBWignore', HERE/'python.py', readers/'stream_client.py', variant]
               if name.startswith('python-') else
               [plan['node'], HERE/'node.mjs', sdk, readers/'stream_client.mjs', variant])
        result = subprocess.run(cmd, input=payload, capture_output=True, timeout=90)
        if result.returncode:
            (output.parent/(name+'-'+variant+'.err')).write_bytes(result.stderr)
            raise ValueError(name)
        report = json.loads(result.stdout)
        assert name.endswith('-'+report['version'])
        return name, report['cases']

    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(call, sorted(plan['sdks'].items())))
    with output.open('x') as f:
        f.write(json.dumps(results, ensure_ascii=False)+'\n')
    for key, data in results.items():
        print(key, sum(r[0]=='completed' for v in data.values() for r in v.values()))


if __name__ == '__main__':
    run(json.loads(Path(sys.argv[1]).read_bytes()), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
