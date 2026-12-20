"""Run in-memory SDK probes against the two unpacked client archives."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-compact-replay-20261220'
PHASE = HERE.parent/'serve-structured-phase-20261219'
CASES = runpy.run_path(str(HERE/'cases.py'))
work, plan = map(Path, sys.argv[1:])
sdk = json.loads(plan.read_bytes())
fixtures = json.dumps(CASES['cases']())
phases = json.dumps(runpy.run_path(str(PHASE/'verify.py'))['fixtures']())


def run(spec):
    key, tag = spec
    root = work/('new' if key == 'phases' else key)
    proof = json.loads(((PRIOR if key=='old' else HERE)/'readback.json').read_bytes())
    for file, pin in proof['files'].items():
        assert sha256((root/file).read_bytes()).hexdigest() == pin
    script = PHASE if key == 'phases' else HERE
    cmd = ([sdk[tag], '-IB', script/'read.py', root] if tag.startswith('python-') else
           ['node', script/'read.mjs', root, sdk[tag]])
    process = subprocess.run(cmd, text=True, input=phases if key=='phases' else fixtures,
                             capture_output=True, timeout=60)
    if process.returncode:
        raise RuntimeError(f'{tag} {key} {process.stderr[:1200]}')
    result = json.loads(process.stdout)
    assert result.pop('tag') == tag
    return key, tag, result


values = dict(old={}, new={}, phases={})
with ThreadPoolExecutor(3) as pool:
    for key, tag, result in pool.map(run, [(key,t) for key in values for t in CASES['BASE']['TAGS']]):
        values[key][tag] = result
        print(key,tag,flush=True)
(HERE/'observations.json.gz').write_bytes(gzip.compress(json.dumps(
    values,ensure_ascii=False,separators=(',', ':')).encode(),mtime=0))
