"""Check pinned SDK outcomes and reproduce from a private map of installed SDK paths."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERSIONS = ["python-" + v for v in ("2.8.1", "2.33.0", "3.42.1", "3.55.1")]
VERSIONS += ["node-6.34.0", "node-7.47.0"]


def expected(node):
    invalid = "TypeError" if node else "ValueError"
    # Each observation records the outcome, GET count and file count returned
    # to the application. Python also records closed response streams.
    rows = {
        "ok": ["ok", 5, 2, 2],
        "missing": ["NotFoundError", 3, 0, 0],
        "expired": ["APIError" if node else "APIStatusError", 5, 0, 1],
        "truncated": [invalid, 5, 0, 2],
        "digest": [invalid, 5, 0, 2],
        "late": ["Error" if node else "ReadError", 5, 0, 2],
        "limit": [invalid, 3, 0, 0],
        "partial": [invalid, 3, 0, 0],
        "extra": [invalid, 3, 0, 0],
        "wrong-input": [invalid, 0, 0, 0],
        "bad-mode": [invalid, 0, 0, 0],
        "malformed": [invalid, 5, 0, 2],
        "first": ["ok", 5, 2, 2],
        "again": ["ok", 5, 2, 2],
    }
    return {k: v[:3] for k, v in rows.items()} if node else rows


def collect(paths):
    tools = json.loads(paths.read_bytes())
    assert set(tools) == set(VERSIONS)
    rows = {}
    for tag, path in tools.items():
        node = tag.startswith("node-")
        cmd = (["node", HERE / "probe.mjs", path, tag] if node else
               [path, "-IB", HERE / "probe.py", tag])
        result = json.loads(subprocess.check_output(cmd, cwd=ROOT, timeout=30))
        modes = {"node": result} if node else result
        for mode, cases in modes.items():
            rows[tag + "-" + mode] = cases
    return rows


def verify():
    source = HERE.parent / "serve-batch-business-20261111"
    files = ["chat-" + name for name in ("poll-6.wire", "input.jsonl", "error.wire", "output.wire")]
    baseline = json.loads((HERE.parent / "serve-batch-result-index-20261221/change-validation.json").read_bytes())
    for name in files:
        f = source / name
        assert sha256(f.read_bytes()).hexdigest() == baseline["inputs"][str(f.relative_to(ROOT))]
    expected_rows = {}
    for tag in VERSIONS:
        node = tag.startswith("node-")
        for mode in (("node",) if node else ("sync", "async")):
            expected_rows[tag + "-" + mode] = expected(node)
    recorded = json.loads(gzip.decompress((HERE / "results.json.gz").read_bytes()))
    assert recorded == expected_rows
    if len(sys.argv) == 2:
        assert collect(Path(sys.argv[1])) == recorded
    else:
        assert len(sys.argv) == 1
    assert sum(len(r) for r in recorded.values()) == 140
    assert sum(v[1] for cases in recorded.values() for v in cases.values()) == 520
    print("140 SDK outcomes checked, 520 GETs", "replayed" if len(sys.argv) == 2 else "recorded")


if __name__ == "__main__":
    verify()
