from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import cases
plan = json.loads(Path(sys.argv[1]).read_bytes())
root = Path.cwd().resolve()
destination = Path(sys.argv[2]).resolve()
destination.mkdir()
specs = cases(root/'docs/evidence/serve-file-list-memory-20261217/wire.json.gz')
data = json.dumps({k:[c.hex() for c in v] for k,v in specs.items()}).encode()


def run(name):
    path = plan['sdks'][name]
    lang, version = name.split('-')
    cmd = ([path, '-IB', here/'python_sdk.py', root] if lang == 'python' else
           [plan['node'], here/'node_sdk.mjs', root, path, version])
    result = subprocess.run(cmd, input=data, capture_output=True, timeout=45)
    (destination/(name+'.log')).write_bytes(result.stderr)
    if result.returncode:
        print(name, 'failed')
        return False
    report = json.loads(result.stdout)
    assert report['version'] == version
    (destination/(name+'.json')).write_bytes(result.stdout)
    for mode, tests in report['reports'].items():
        print(name, mode, len(tests), sum(t['gets'] for t in tests.values()))
    return True


with ThreadPoolExecutor(6) as pool:
    assert all(list(pool.map(run,plan['sdks'])))
