"""Offline verification of Responses planning and both published selectors."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from inputs import rows


def verify():
    previous = HERE.parent / "serve-mcp-mixed-resume-20261221"
    reference = json.loads((previous / "after-link.json").read_bytes())
    link = json.loads((HERE / "probe-link.json").read_bytes())
    for key in ("manifest", "engine", "linked"):
        assert link[key] == reference[key]
    assert len(link["linked"]) == 14
    source = gzip.decompress((previous / "sources.json.gz").read_bytes())
    assert sha256(source).hexdigest() == link["manifest"] and len(json.loads(source)) == 1157
    probe = HERE.parent / "serve-responses-generation-graph-20261217/recheck.cpp"
    assert link["inputs"] == {"probe.cpp": sha256(probe.read_bytes()).hexdigest()}
    assert len(link["binary"]) == 64
    records = json.loads(gzip.decompress((HERE / "observed.json.gz").read_bytes()))
    counts = Counter()
    errors = Counter()
    seen = set()
    keys = {"application", "openapi_selected", "openapi_combined", "bundle_selected",
            "bundle_combined", "lookup_openapi_selected", "lookup_bundle_selected"}
    for (label, request), record in zip(rows(), records, strict=True):
        count, beta = request["count"], request["beta"]
        assert (label, count, beta) not in seen
        seen.add((label, count, beta))
        payload = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
        assert record["name"] == label and record["sha256"] == sha256(payload.encode()).hexdigest()
        actual = record["native"]
        valid = actual["accepted"]
        assert actual["status"] == (200 if valid else 400)
        errors[actual["code"]] += 1
        before, after = record["baseline"], record["candidate"]
        assert before.keys() == after.keys() == keys
        for key in keys:
            live = not (count and key.startswith("lookup_"))
            assert before[key] is (live and before["application"])
            assert after[key] is (live and valid)
        counts[count, beta, valid, before["application"]] += 1
    assert len(records) == 1340
    assert errors == {"": 770, "invalid_request": 88, "invalid_output_constraint": 330,
                      "invalid_tool_search_schema": 152}
    expected = Counter()
    for count in (False, True):
        for beta in (False, True):
            expected[count, beta, True, True] = 194 if count else 191
            expected[count, beta, False, True] = 115 if count else 114
            expected[count, beta, False, False] = 26 if count else 30
    assert counts == expected
    tests = (HERE / "unit.txt").read_text()
    assert tests.count(" ... ok\n") == 56 and "Ran 56 tests in" in tests and tests.endswith("\nOK\n")
    print("Responses planning: 1340 requests, 458 baseline mismatches, 9380 candidate checks passed")
    if len(sys.argv) == 2:
        observed = json.loads(Path(sys.argv[1]).read_bytes())
        assert observed == [r["candidate"] for r in records]
        print("Published profiles match the retained candidate")


if __name__ == "__main__":
    verify()
