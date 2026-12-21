"""Repeat the 116 original SSE recovery cases against one reader tree."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

prior = Path("docs/evidence/serve-sse-wire-20261220")
root, versions, output = map(Path,sys.argv[1:])
pins = json.loads((prior/"change-validation.json").read_bytes())["artifacts"]
for name in ["cases.py","observed.json.gz","read.py","read.mjs"]:
    path = prior / name
    assert sha256(path.read_bytes()).hexdigest() == pins[str(path)]
sdks = json.loads(versions.read_bytes())
expected = json.loads(gzip.decompress((prior/"observed.json.gz").read_bytes()))
assert sdks.keys() == expected.keys()
cases = runpy.run_path(str(prior/"cases.py"))["fixtures"](prior.parent)
assert len(cases["rows"]) == 116


def replay(tag):
    cmd = ([sdks[tag],"-IB",prior/"read.py",root] if tag.startswith("python-")
           else ["node",prior/"read.mjs",root,sdks[tag]])
    proc = subprocess.run(cmd,input=json.dumps(cases),text=True,capture_output=True,timeout=60)
    if proc.returncode:
        raise RuntimeError((tag,proc.stderr[-760:]))
    return tag,json.loads(proc.stdout)


with ThreadPoolExecutor(3) as pool:
    results = dict(pool.map(replay,sdks))
output.write_text(json.dumps(results,sort_keys=True))
controls = prior.parent/"serve-response-stream-end-20261221/verify.py"
runpy.run_path(str(controls))["regression"](results)
