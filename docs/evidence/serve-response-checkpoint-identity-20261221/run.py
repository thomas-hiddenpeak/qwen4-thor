"""Verify Python/Node round trips and SDK behavior with local fixture keys only."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
import scenarios
source, packages, out = map(Path,sys.argv[1:4])
sdks = json.loads(packages.read_bytes())


def invoke(command, **data):
    proc = subprocess.run(command,input=json.dumps(data),text=True,capture_output=True,timeout=55)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-1230:])
    return json.loads(proc.stdout)


def tokens(root):
    cmd = [[sys.executable,"-IB",here/"vector.py",root], ["node",here/"vector.mjs",root]]
    return [invoke(c,vectors=scenarios.vectors()) for c in cmd]


py, js = tokens(source)
assert py==js
for v,command in [(py,["node",here/"vector.mjs",source]),
                  (js,[sys.executable,"-IB",here/"vector.py",source])]:
    assert invoke(command,vectors=scenarios.vectors(),saved=v)==v
old = None
if len(sys.argv)==5:
    old,_ = tokens(Path(sys.argv[4]))
    for command in (["node",here/"vector.mjs",source],[sys.executable,"-IB",here/"vector.py",source]):
        assert invoke(command,vectors=scenarios.vectors(),saved=old)==old
rows = dict(scenarios.unsequenced() if out.name.startswith("slim-") else scenarios.rows())


def run(tag):
    python = tag.startswith("python-")
    command = ([sdks[tag],"-IB",here/"read.py",source] if python else ["node",here/"read.mjs",source,sdks[tag]])
    reply = invoke(command, rows=rows, tokens=js if python else py,
                   live=out.name.startswith("live-"), vectors=scenarios.vectors())
    assert reply.pop("tag")==tag
    return tag,reply


with ThreadPoolExecutor(3) as pool:
    data = dict(pool.map(run,sdks))
def summary(values):
    return {k:[t.split(".")[0],len(t),sha256(t.encode()).hexdigest()] for k,t in values.items()}

out.write_text(json.dumps(dict(sdk=data,cross=summary(py),legacy=summary(old) if old else None)))
print(Counter((rows[k]["valid"],v[1]) for clients in data.values() for suite in clients.values()
              for k,v in suite.items()))
