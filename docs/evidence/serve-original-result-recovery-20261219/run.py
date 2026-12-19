"""Run old, unchanged and bound modes in separate SDK processes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import fixtures

paths = json.loads(Path(sys.argv[1]).read_bytes())
work = Path(sys.argv[2]).resolve()
data = json.dumps(fixtures(json.loads((work / "native.json").read_bytes()))).encode()


def exercise(tag):
    output = {}
    for mode in ("old", "unbound", "bound"):
        root = work / ("old" if mode == "old" else "new")
        command = ([paths[tag], "-IB", HERE/"targets.py", root, mode] if tag.startswith("python-")
                   else ["node", HERE/"targets.mjs", root, paths[tag], mode])
        completed = subprocess.run(command, input=data, capture_output=True, timeout=60)
        if completed.returncode:
            raise RuntimeError(tag, mode, completed.stderr[-1000:])
        result = json.loads(completed.stdout)
        assert list(result) == [tag]
        output[mode] = result[tag]
    assert output["old"] == output["unbound"]
    print(tag, len(output["old"]), len(output["bound"]), flush=True)
    return tag, output


with ThreadPoolExecutor(max_workers=4) as pool:
    results = dict(pool.map(exercise, paths))
(work/"results.json").write_text(json.dumps(results))
