"""Use the six pinned SDK installations supplied in a local sdk-plan.json."""
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import cases


def capture(sdk_plan):
    records = {}
    payload = json.dumps(cases()).encode()
    for name, path in json.loads(sdk_plan.read_bytes())["sdks"].items():
        if name.startswith("python-"):
            command = [path, "-IB", HERE / "python_sdk.py"]
        else:
            command = ["node", HERE / "node_sdk.mjs", path]
        output = json.loads(subprocess.check_output(command, input=payload, timeout=45))
        assert output["version"] == name
        records[name] = output["rows"]
    return records


if __name__ == "__main__":
    raw = json.dumps(capture(Path(sys.argv[1])), sort_keys=True, separators=(",", ":")).encode()
    with Path(sys.argv[2]).open("xb") as stream:
        stream.write(gzip.compress(raw, mtime=0))
