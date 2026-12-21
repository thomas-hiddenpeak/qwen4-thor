"""Exercise the same reader tree in six official SDK installations."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import cases

root, plan, out = map(Path,sys.argv[1:])
sdks = json.loads(plan.read_bytes())
assert sdks.keys() == cases.sdks()
selection = cases.late if out.name.startswith("late-") else cases.review if out.name.startswith("review-") else cases.rows
data = json.dumps(dict(selection()))


def run(tag):
    command = ([sdks[tag],"-IB",here/"read.py",root] if tag.startswith("python-")
               else ["node",here/"read.mjs",root,sdks[tag]])
    proc = subprocess.run(command,input=data,text=True,capture_output=True,timeout=80)
    if proc.returncode:
        raise RuntimeError((tag,proc.stderr[-1220:]))
    value = json.loads(proc.stdout)
    assert value.pop("tag") == tag
    return tag, value


with ThreadPoolExecutor(3) as pool:
    result = dict(pool.map(run,sdks))
out.write_text(json.dumps(result,sort_keys=True))
print(sum(len(entries) for value in result.values() for entries in value.values()), "SDK reads")
