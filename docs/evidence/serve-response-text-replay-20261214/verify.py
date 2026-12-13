"""Offline L1 readback. Require the exact native streams, pre-fix IDs and SDK decisions."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import ROOT, matrix, read, transport


def load(path):
    return json.loads(path.read_bytes())


def main():
    rows = matrix()
    expected = {k: row["valid"] for k, row in rows.items()}
    assert len(rows) == 30
    assert {name for name in rows if expected[name]} == {
        "project", "speech", "lookup", "suffix", "middle", "refusal"}
    assert [len(row["events"]) for row in rows.values() if "wire" in row] == [48, 24]
    assert rows["project"]["resource"] == rows["visible-title"]["resource"]
    assert rows["project"]["events"][8]["delta"] != rows["visible-title"]["events"][8]["delta"]
    assert load(HERE / "before.json") == dict.fromkeys(rows, True)
    prior = load(HERE.parent / "serve-response-tool-policy-20261214/change-validation.json")["inputs"]
    for path in ("tools/serve_responses/stream_client.py", "tools/serve_responses/stream_client.mjs"):
        assert prior[path] != hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
    assert read(ROOT / "tools/serve_responses", "after") == load(HERE / "after.json") == expected
    assert {k: row["valid"] for k, row in transport().items()} == expected
    results = load(HERE / "sdk.json")
    assert set(results) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                            "node-6.34.0", "node-7.47.0"}
    assert all(verdicts == expected for verdicts in results.values())
    print("Three paths, 72 interruption positions, six SDK records, 6 accepted and 24 rejected.")


if __name__ == "__main__":
    main()
