"""Recheck the original cases that enter the corrected replacement paths."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1] == "--run":
        matrix.FAULTS = ("empty", "usage")
        asyncio.run(matrix.exercise(int(sys.argv[2]), sys.argv[3]))
    else:
        sdks = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for i, py in enumerate(("2.8.1", "2.33.0", "3.42.1", "3.55.1")):
            node = ("node-6.34.0", "node-7.47.0")[i % 2]
            cmd = [sdks["python-" + py], "-IB", __file__, "--run", str(i), sdks[node]]
            results["python-" + py] = json.loads(subprocess.check_output(cmd, timeout=50))
        print(json.dumps(results, sort_keys=True))
