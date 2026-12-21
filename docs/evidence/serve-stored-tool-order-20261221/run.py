"""Isolated old and new archives, with SDK package paths supplied locally."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from scenarios import scenarios, indexed, review

source = Path(sys.argv[1])
packages = json.loads(Path(sys.argv[2]).read_bytes())
select = {():scenarios, ("--indexed",):indexed, ("--review",):review}
data = json.dumps(select[tuple(sys.argv[4:])]())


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
Path(sys.argv[3]).write_text(json.dumps(results))
for key, signature in (("prior", 0), ("replay", 1)):
    print(key, Counter(row[signature][1] for group in results.values()
                       for outputs in group.values() for row in outputs.values()))
