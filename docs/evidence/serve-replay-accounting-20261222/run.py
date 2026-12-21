"""Isolated old and new archives, with SDK package paths supplied locally."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gzip
import json
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from fixtures import PRIOR, rows

source = Path(sys.argv[1])
packages = json.loads(Path(sys.argv[2]).read_bytes())
data = json.dumps(rows())

def run(tag):
    command = ([packages[tag], "-IB", PRIOR / "read.py", source] if tag.startswith("python-")
               else ["node", PRIOR / "read.mjs", source, packages[tag]])
    process = subprocess.run(command, input=data, text=True, capture_output=True, timeout=130)
    if process.returncode:
        raise RuntimeError(f"{tag}: {process.stderr[:1800]}")
    result = json.loads(process.stdout)
    assert result.pop("tag") == tag
    return tag, result


with ThreadPoolExecutor(3) as pool:
    results = dict(pool.map(run, packages))
Path(sys.argv[3]).write_bytes(gzip.compress(json.dumps(results, sort_keys=True).encode(), mtime=0))
for key, signature in (("prior", 0), ("replay", 1)):
    print(key, Counter(row[signature][1] for group in results.values()
                       for outputs in group.values() for row in outputs.values()))
