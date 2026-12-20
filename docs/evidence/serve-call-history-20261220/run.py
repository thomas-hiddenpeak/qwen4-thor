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
PRIOR = HERE.parent/'serve-structured-dispatch-20261220'
CASES = runpy.run_path(str(HERE/'cases.py'))
work, plan = map(Path, sys.argv[1:])
sdk = json.loads(plan.read_bytes())
cases = CASES['cases']()
fixtures = json.dumps(cases)
review = json.dumps({k:v for k,v in cases.items() if v.get('mutate') or k.startswith('local/')})
regression = json.dumps(runpy.run_path(str(PRIOR/'cases.py'))['cases']())


def run(spec):
    key, tag = spec
    root = work/('new' if key == 'regression' else key)
    proof = json.loads(((PRIOR if key=='old' else HERE)/
                        ('review-package.json' if key=='review' else 'readback.json')).read_bytes())
    for file, pin in proof['files'].items():
        assert sha256((root/file).read_bytes()).hexdigest() == pin
    script = PRIOR if key == 'regression' else HERE
    cmd = ([sdk[tag], '-IB', script/'read.py', root] if tag.startswith('python-') else
           ['node', script/'read.mjs', root, sdk[tag]])
    payload = dict(regression=regression,review=review).get(key,fixtures)
    process = subprocess.run(cmd, text=True, input=payload,
                             capture_output=True, timeout=60)
    if process.returncode:
        raise RuntimeError(f'{tag} {key} {process.stderr[:1200]}')
    result = json.loads(process.stdout)
    assert result.pop('tag') == tag
    return key, tag, result


values = dict(old={}, new={}, review={}, regression={})
with ThreadPoolExecutor(3) as pool:
    for key, tag, result in pool.map(run, [(key,t) for key in values for t in CASES['BASE']['TAGS']]):
        values[key][tag] = result
        print(key,tag,flush=True)
(HERE/'observations.json.gz').write_bytes(gzip.compress(json.dumps(
    values,ensure_ascii=False,separators=(',', ':')).encode(),mtime=0))
