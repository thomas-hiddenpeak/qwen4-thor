"""Replay historical outputs with six SDKs and no sockets or server."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit.recorded_terminal_rows import cases

if not __debug__:
    raise SystemExit('Run with assertions enabled')
source = Path(sys.argv[1])
packages = json.loads(Path(sys.argv[2]).read_bytes())
assert set(packages) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                         'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}


def run(tag):
    command = ([packages[tag], '-IB', HERE/'read.py', source] if tag.startswith('python-')
               else ['node', HERE/'read.mjs', source, packages[tag]])
    process = subprocess.run(command, input=json.dumps(cases(tag)), text=True,
                             capture_output=True, timeout=60)
    if process.returncode:
        raise RuntimeError(tag + ': ' + process.stderr[-1400:])
    result = json.loads(process.stdout)
    assert result.pop('sdk') == tag
    return tag, result


with ThreadPoolExecutor(3) as pool:
    observations = dict(pool.map(run, sorted(packages)))
data = json.dumps(observations, sort_keys=True).encode()
Path(sys.argv[3]).write_bytes(gzip.compress(data, mtime=0))
print(len(observations), 'SDKs,', sum(len(steps) for sdk in observations.values()
      for mode in sdk.values() for steps in mode.values()), 'GETs in memory')
