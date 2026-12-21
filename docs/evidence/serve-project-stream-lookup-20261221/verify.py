"""Check all pre/post rows without importing SDKs or opening operation directories."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import cases

SDK = {"python-" + v for v in ("2.8.1", "2.33.0", "3.42.1", "3.55.1")}
SDK.update({"node-6.34.0", "node-7.47.0"})


def verify(initial, fixed):
    assert initial.keys() == fixed.keys() == SDK
    counts, methods = Counter(), Counter()
    for tag in sorted(SDK):
        python = tag.startswith("python-")
        modes = ("sync", "async") if python else ("node",)
        groups = {m + "/" + s for m in modes for s in ("ordinary", "beta")}
        assert initial[tag].keys() == fixed[tag].keys() == groups
        for group in groups:
            before, after = initial[tag][group], fixed[tag][group]
            assert before.keys() == after.keys() == dict(cases()).keys()
            for case, observed in after.items():
                cut, kind = case.split("/")
                prior = current = {
                    "http": "ConflictError", "lost": "APIConnectionError", "clean": "completed",
                    "missing": "lookup_invalid", "mixed": "lookup_invalid", "after_done": "lookup_invalid",
                }.get(kind, "lookup_remote")
                if kind in ("unnamed", "message", "named"):
                    prior = "APIError" if python else "lookup_invalid"
                known, final = cut != "0", kind == "clean"
                route = ["call", "answer"] + ([] if final else ["get" if known else "lookup"])
                expected = dict(first=current, known=known, final=final, methods=route, revision=792)
                if python:
                    expected["reads"] = 1
                assert observed == expected, (tag, group, case)
                assert before[case] == dict(expected, first=prior), (tag, group, case)
                counts[prior, current] += 1
                methods[route[-1]] += 1
    assert counts == {("APIError", "lookup_remote"): 144, ("lookup_invalid", "lookup_remote"): 36,
                      ("lookup_remote", "lookup_remote"): 80, ("lookup_invalid", "lookup_invalid"): 180,
                      ("ConflictError", "ConflictError"): 20, ("APIConnectionError", "APIConnectionError"): 20,
                      ("completed", "completed"): 20}
    assert methods == {"get": 300, "lookup": 180, "answer": 20}
    print("500 pairs, 180 corrected, 320 unchanged, 300 GET, 180 lookup-only, 20 immediate proofs")


if __name__ == "__main__":
    verify(*(json.loads(gzip.decompress((here / (name + ".json.gz")).read_bytes()))
             for name in ("before", "after")))
