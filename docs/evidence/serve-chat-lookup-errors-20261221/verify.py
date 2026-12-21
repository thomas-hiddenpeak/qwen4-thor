"""Verify saved handoffs, SDK identities, read counts and method traces offline."""
import gzip
import json
from pathlib import Path
import platform
import sys

HERE = Path(__file__).resolve().parent
PYTHON = ("2.8.1", "2.33.0", "3.42.1", "3.55.1")
NODE = ("6.34.0", "7.47.0")
CASES = {"empty", "split", "usage", "conflict", "repeat", "mixed", "late"}


def check(filename, fixed):
    data = json.loads(gzip.decompress((HERE / filename).read_bytes()))
    assert data.keys() == {"python-" + v for v in PYTHON}
    rows = 0
    for index, py in enumerate(PYTHON):
        groups = data["python-" + py]
        assert len(groups) == 4
        for mode, version in (("sync", "ChatClient"), ("async", py)):
            node_first = (index >= 2) != (mode == "async")
            versions = [version, NODE[index % 2]]
            if node_first:
                versions.reverse()
            direction = "node-" + mode if node_first else mode + "-node"
            for fmt, revision in (("text", 792), ("json", 794)):
                cases = groups[direction + "/" + fmt]
                assert cases.keys() == CASES
                for fault, case in cases.items():
                    first = "lookup_invalid" if fault == "late" else "lookup_remote"
                    result = first
                    calls = []
                    if fixed:
                        if fault in ("late", "mixed"):
                            result = "lookup_invalid"
                        else:
                            calls.append("tool-lookup")
                            if fault == "conflict":
                                result = "lookup_invalid"
                            elif fault != "repeat":
                                calls.append("answer-first")
                                result = revision
                    ok = result == revision
                    if fixed and index == 0 and direction == "node-async" and fmt == "json" and fault == "conflict":
                        isolated = json.loads((HERE / "isolated.json").read_bytes())
                        # Keep the original open/close even though it invalidates this interval.
                        assert case == dict(isolated, start=dict(isolated["start"], reads=[32, 16]))
                        case = isolated
                    assert case == dict(
                        start=dict(version=versions[0], result=first, methods=["tool-first"], reads=[],
                                   claim=False, final=False, unchanged=True),
                        resume=dict(version=versions[1], result=result, methods=calls, claim=ok,
                                    reads=[32, 16] if ok else [], final=ok,
                                    unchanged=not ok or fault == "usage")), (direction, fmt, fault, case)
                    rows += 1
    assert rows == 112
    print(filename, rows, "host handoffs verified")


def review(fixed):
    filename = "review-after.json.gz" if fixed else "review-before.json.gz"
    data = json.loads(gzip.decompress((HERE / filename).read_bytes()))
    assert data.keys() == {"2.8.1", "3.55.1"}
    for py, node in zip(("2.8.1", "3.55.1"), NODE):
        assert len(data[py]) == 6
        for fmt, revision in (("text", 792), ("json", 794)):
            for fault in ("id", "model", "late"):
                late = fault == "late"
                ok = fixed or late
                first = dict(result="lookup_remote" if late and not fixed else "lookup_invalid",
                             version=py, reads=[], unchanged=ok, methods=["tool-lookup"],
                             claim=False, final=False)
                second = dict(result=revision if ok else "lookup_invalid", version=py,
                              reads=[32, 16] if ok else [], unchanged=late,
                              methods=(["tool-lookup", "answer-first"] if ok else
                                       ["tool-lookup"] if fault == "id" else []), claim=ok, final=ok)
                assert data[py][fmt + "/" + fault] == [node, first, second]
    print(filename, "12 review handoffs verified")


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1:] == ["--device"]:
        print(json.dumps(dict(arch=platform.machine(), model=Path("/proc/device-tree/model")
                              .read_bytes().rstrip(b"\0").decode()), indent=2))
        sys.exit()
    device = json.loads((HERE / "device.json").read_bytes())
    assert device["arch"] == "aarch64" and "Thor" in device["model"]
    check("before.json.gz", False)
    check("after.json.gz", True)
    review(False)
    review(True)
    original = json.loads(gzip.decompress((HERE / "after.json.gz").read_bytes()))
    recheck = json.loads(gzip.decompress((HERE / "recheck.json.gz").read_bytes()))
    assert recheck == {sdk: {pair: {k: cases[k] for k in ("empty", "usage")}
                             for pair, cases in groups.items()}
                       for sdk, groups in original.items()}
    print("32 affected handoffs rechecked")
