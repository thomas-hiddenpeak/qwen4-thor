"""Isolated old and new archives, with SDK package paths supplied locally."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import sdk_cases

source = Path(sys.argv[1])
packages = json.loads(Path(sys.argv[2]).read_bytes())
cases = dict(sdk_cases(json.loads(Path(sys.argv[3]).read_bytes())))
data = json.dumps(cases)


def run(tag):
    command = ([packages[tag], "-IB", here / "read.py", source] if tag.startswith("python-")
               else ["node", here / "read.mjs", source, packages[tag]])
    process = subprocess.run(command, input=data, text=True, capture_output=True, timeout=130)
    if process.returncode:
        raise RuntimeError(f"{tag}: {process.stderr[:1800]}")
    result = json.loads(process.stdout)
    assert result.pop("tag") == tag
    return tag, result


with ThreadPoolExecutor(3) as pool:
    results = dict(pool.map(run, packages))
Path(sys.argv[4]).write_text(json.dumps(results))
for tag, readers in results.items():
    counts = Counter((x[1],cases[k]["valid"]) for items in readers.values() for k,x in items.items())
    print(tag, sum(counts.values()), counts)
