"""Run each old or new client delivery in a separate interpreter. No sockets."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from tag_cases import cases

plan = json.loads(Path(sys.argv[1]).read_bytes())
client, out = map(lambda p: Path(p).resolve(), sys.argv[2:4])
out.mkdir(exist_ok=True)
raw = json.dumps(cases()).encode()
jobs = {}
for name, exe in plan['sdks'].items():
    jobs[name] = ([exe, '-IB', here/'reader.py', client] if name.startswith('python-')
                  else [plan['node'], here/'reader.mjs', client, exe])


def run(name):
    if len(sys.argv) > 4 and name not in sys.argv[4:]:
        return 0
    with (out/(name+'.json')).open('xb') as dst, (out/(name+'.log')).open('xb') as err:
        code = subprocess.run(jobs[name], input=raw, stdout=dst, stderr=err, timeout=60).returncode
    print(name, code, flush=True)
    return code


with ThreadPoolExecutor(4) as pool:
    raise SystemExit(max(pool.map(run, jobs)))
