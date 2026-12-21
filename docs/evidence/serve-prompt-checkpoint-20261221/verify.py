"""Recheck recorded paired client behavior without SDKs, keys or a live service."""
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import scenarios

def result(side):
    if len(sys.argv) > 1:
        return json.loads((Path(sys.argv[1]) / (side + "-sdk.json")).read_bytes())
    return json.loads(gzip.decompress((here / (side + ".json.gz")).read_bytes()))


old, new = result("old"), result("new")
assert old["legacy"] is None and old["cross"] == new["legacy"]
assert old["cross"].keys() == new["cross"].keys() == scenarios.vectors().keys()
assert old["cross"]["sparse"] == new["cross"]["sparse"]
assert len(new["cross"]) == 11
for label, (version, length, digest) in new["cross"].items():
    assert old["cross"][label][0] == "q4t_rc1"
    assert version == ("q4t_rc1" if label == "sparse" else "q4t_rc2")
    assert 0 < length <= 512 and len(bytes.fromhex(digest)) == 32
assert len({v[2] for v in new["cross"].values()}) == 11

sdks = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
        "node-6.34.0", "node-7.47.0"}
rows = dict(scenarios.rows())
assert len(rows) == 120 and old["sdk"].keys() == new["sdk"].keys() == sdks
for data in (old, new):
    good = rejected = 0
    for tag, suites in data["sdk"].items():
        assert suites.keys() == ({"node"} if tag.startswith("node-") else {"sync", "asynchronous"})
        for suite, cases in suites.items():
            assert cases.keys() == rows.keys()
            for name, row in rows.items():
                refused = data is new and not row["valid"]
                advanced = not refused and row["action"] == "resume"
                state = "Prompt tool setting changed during response" if refused else "delivered"
                position = row["last"] if advanced else row["after"]
                expected = [[row["action"]], state, position, advanced, not advanced]
                assert cases[name] == expected, (tag, suite, name, cases[name])
                good += row["valid"]
                rejected += refused
    assert good == 240 and rejected == (960 if data is new else 0)
review_rows = dict(scenarios.review_rows())
assert len(review_rows) == 30
for side in ("review-first", "review-new"):
    stored = (json.loads((Path(sys.argv[1]) / (side+".json")).read_bytes()) if len(sys.argv)>1 else
              json.loads(gzip.decompress((here / (side + ".json.gz")).read_bytes())))
    assert stored["cross"] == new["cross"] and stored["sdk"].keys() == sdks
    for tag, suites in stored["sdk"].items():
        assert suites.keys() == new["sdk"][tag].keys()
        for suite, cases in suites.items():
            assert cases.keys() == review_rows.keys()
            for name, row in review_rows.items():
                kind = name.split("/")[1]
                error = {"null": "Invalid prompt text object", "empty": "Missing prompt text format",
                         "format-null": "Invalid prompt text format", "unknown": "Invalid prompt text format"}
                state = error.get(kind, "delivered") if side=="review-new" else "delivered"
                advanced = state=="delivered" and row["action"]=="resume"
                assert cases[name]==[[row["action"]],state,30 if advanced else 2,advanced,not advanced], name
counts = json.loads((here/"units.json").read_bytes())
assert counts == {"python": {"exit_code": 0, "tests": 376}, "node": {"exit_code": 0, "tests": 367}}
print("11 paired checkpoint vectors, 1200 paired SDK recoveries, 960 corrected refusals, 300 review pairs, 743 unit tests")
