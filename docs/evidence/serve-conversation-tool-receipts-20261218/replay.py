"""Run each old or new client delivery in a separate interpreter. No sockets."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import fixtures

plan = json.loads(Path(sys.argv[1]).read_bytes())
client, out = map(lambda p: Path(p).resolve(), sys.argv[2:4])
out.mkdir(exist_ok=True)
evals = False
raw = json.dumps(fixtures()).encode()
jobs = {}
for name, exe in plan['sdks'].items():
    jobs[name] = ([exe, '-IB', here.parent/'serve-sdk-reference-receipts-20261218'/'targets.py', client] if name.startswith('python-')
                  else [plan['node'], here.parent/'serve-sdk-reference-receipts-20261218'/'targets.mjs', client, exe])


def run(name):
    if not evals and len(sys.argv) > 4 and name not in sys.argv[4:]:
        return 0
    with (out/(name+'.json')).open('xb') as dst, (out/(name+'.log')).open('xb') as err:
        code = subprocess.run(jobs[name], input=raw, stdout=dst, stderr=err, timeout=60).returncode
    print(name, code, flush=True)
    return code


with ThreadPoolExecutor(4) as pool:
    raise SystemExit(max(pool.map(run, jobs)))
