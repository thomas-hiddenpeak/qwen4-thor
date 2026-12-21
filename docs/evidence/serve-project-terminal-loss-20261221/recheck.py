"""Recheck the two non-completed terminal paths affected by the review fix."""
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
run = """import asyncio,sys
sys.path.insert(0,sys.argv[1])
import matrix
matrix.FAULTS = ("failed", "incomplete")
asyncio.run(matrix.exercise(int(sys.argv[2]), sys.argv[3]))
"""
sdks = json.loads(Path(sys.argv[1]).read_bytes())
results = {}
for i, name in enumerate(("python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1")):
    node = ("node-6.34.0", "node-7.47.0")[i % 2]
    data = subprocess.check_output([sdks[name], "-IB", "-c", run, here, str(i), sdks[node]], timeout=95)
    results[name] = json.loads(data)
print(json.dumps(results, sort_keys=True))
