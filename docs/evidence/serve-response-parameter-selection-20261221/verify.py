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
    from review_cases import rows as review_rows
    from caller_cases import rows as caller_rows
    from history_cases import rows as history_rows
    suites = ((review_rows, "review", "first", 224, 96, 24, 59),
              (caller_rows, "caller", "second", 88, 32, 24, 60),
              (history_rows, "history", "third", 272, 0, 48, 61))
    for index, (samples, filename, version, accepted, limits, failures, total) in enumerate(suites, 2):
        review = json.loads(gzip.decompress((HERE / f"{filename}.json.gz").read_bytes()))
        codes = Counter()
        for (name, request), record in zip(samples(), review, strict=True):
            payload = json.dumps(request)
            assert record["name"] == name and record["sha256"] == sha256(payload.encode()).hexdigest()
            actual = record["native"]
            codes[actual["status"], actual["code"]] += 1
            assert actual["accepted"] is (actual["status"] == 200)
            if actual["status"] == 503:
                space = request["body"]["tools"][0]["type"] == "namespace"
                prefix = "tools[0].tools[0]" if space else "tools[0]"
                assert actual["param"] == prefix + ".parameters"
            first, final = record[version], record["candidate"]
            assert first.keys() == final.keys() == keys
            for key in keys:
                live = not (request["count"] and key.startswith("lookup_"))
                assert first[key] is live and final[key] is (live and actual["accepted"])
        expected = {(200, ""): accepted, (400, "invalid_output_constraint"): failures}
        if limits:
            expected[503, "constraint_resource_exhausted"] = limits
        assert codes == expected
        tests = (HERE / f"{filename}-unit.txt").read_text()
        assert tests.count(" ... ok\n") == total and f"Ran {total} tests in" in tests
        assert tests.endswith("\nOK\n")
        print(filename, len(review), "requests,", limits + failures, "previous mismatches,",
              len(keys) * len(review), "final checks passed")
        if len(sys.argv) > index:
            assert json.loads(Path(sys.argv[index]).read_bytes()) == [r["candidate"] for r in review]
    if len(sys.argv) > 1:
        observed = json.loads(Path(sys.argv[1]).read_bytes())
        assert observed == [r["candidate"] for r in records]
        print("Published profiles match the retained candidate")


if __name__ == "__main__":
    verify()
