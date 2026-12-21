"""Collect public classifications and recovery actions only. Run in the target checkout."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(Path.cwd())]
from cases import cases
from tools.examples.test_response_project_receipt import RecordedResponses

plan, out = map(Path, sys.argv[1:])
sdks = json.loads(plan.read_bytes())
rec = RecordedResponses()
rec.structured()
sample = json.dumps(dict(cases=dict(cases()), call=rec.call, answer=rec.answer, frames=rec.events(),
                         caps=rec.caps, options=rec.options))


def execute(tag):
    cmd = ([sdks[tag], "-IB", here / "probe.py"] if tag.startswith("python-")
           else ["node", here / "probe.mjs", sdks[tag]])
    proc = subprocess.run(cmd, input=sample, capture_output=True, text=True, timeout=135)
    if proc.returncode:
        raise ValueError((tag, proc.stderr[-1000:]))
    obj = json.loads(proc.stdout)
    assert obj["tag"] == tag
    return tag, obj["groups"]


with ThreadPoolExecutor(4) as workers:
    results = dict(workers.map(execute, sdks))
out.write_text(json.dumps(results, sort_keys=True))
print(sum(len(rows) for groups in results.values() for rows in groups.values()), "project lookups")
