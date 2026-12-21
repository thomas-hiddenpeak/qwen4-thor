"""Isolate the single file-watch interval that overlapped a repository search."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    assert __debug__
    if sys.argv[1] == "--run":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from matrix import pair
        print(json.dumps(asyncio.run(pair(sys.argv[2], True, True, "conflict", True)), indent=2))
    else:
        sdks = json.loads(Path(sys.argv[1]).read_bytes())
        subprocess.run([sdks["python-2.8.1"], "-IB", __file__, "--run", sdks["node-6.34.0"]],
                       check=True, timeout=30)
