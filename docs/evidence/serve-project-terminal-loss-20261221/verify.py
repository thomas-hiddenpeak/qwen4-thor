"""Verify the host observations without SDKs or live operations."""
from collections import Counter
import gzip
import json
from pathlib import Path
import platform
import sys

HERE = Path(__file__).resolve().parent
VERSIONS = ["2.8.1", "2.33.0", "3.42.1", "3.55.1"]
MODES = ("failed", "incomplete", "phase", "same", "malformed")


def load(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def classify(kind, structured):
    if kind == "malformed":
        return dict(error="Missing or different message")
    if kind == "phase" and structured:
        return dict(error="Missing or ambiguous structured response")
    return dict(status=kind if kind in ("failed", "incomplete") else "completed",
                phase="commentary" if kind == "phase" else None)


def verify(data, controls, fixed):
    assert set(data) == {"python-" + v for v in VERSIONS}
    counts = Counter()
    for i, version in enumerate(VERSIONS):
        pair = data["python-" + version]
        other = ["6.34.0", "7.47.0"][i % 2]
        assert len(pair) == 4
        for beta in (False, True):
            structured = bool(i // 2) != beta
            revision = 794 if structured else 792
            route = ("beta" if beta else "ordinary") + ("/json" if structured else "/text")
            for asynchronous in (False, True):
                node_first = bool(i % 2) != asynchronous
                mode = "async" if asynchronous else "sync"
                key = ("node-" + mode if node_first else mode + "-node") + "/" + route
                first, second = (other, version) if node_first else (version, other)
                cases = pair[key]
                assert set(cases) == set(MODES)
                for kind in MODES:
                    control = classify(kind, structured)
                    assert controls[route][kind] == control
                    valid = "error" not in control
                    conflict = valid and kind != "same"
                    blocked = fixed and conflict
                    counts["conflict" if conflict else "same" if valid else "invalid"] += 1
                    expected = dict(start=dict(
                        methods=["call", "answer"], reads=[32, 16], version=first,
                        history=fixed and valid, final=False,
                        result="lookup_invalid" if fixed and not valid else "lookup_remote"),
                        resume=dict(methods=["get"], reads=[], version=second, history=True,
                                    final=not blocked, result="lookup_invalid" if blocked else revision))
                    assert json.dumps(cases[kind], sort_keys=True) == json.dumps(expected, sort_keys=True), (key, kind)
    assert counts == {"conflict": 40, "same": 16, "invalid": 24}
    print("after" if fixed else "before", dict(counts), "conflicting proofs", 0 if fixed else 40)


def projections(data, fixed):
    kinds = {"empty", "missing", "null", "bad-item", "extra-failed", "extra-incomplete",
             "diagnostic-failed", "diagnostic-incomplete", "partial-incomplete",
             "verified-partial-incomplete"}
    assert len(data) == 40
    for source in ("python", "node"):
        first, second = ("3.55.1", "7.47.0") if source == "python" else ("7.47.0", "3.55.1")
        for route in ("ordinary", "beta"):
            for kind in kinds:
                key = "/".join((source, route, kind))
                row = data[key]
                if not fixed and kind == "missing" and source == "python":
                    assert row == dict(uncategorized="KeyError(output)")
                    continue
                pin = kind in ("empty", "verified-partial-incomplete")
                if not fixed and kind in ("extra-failed", "extra-incomplete", "bad-item"):
                    pin = True
                code = "lookup_remote" if pin else "lookup_invalid"
                if not fixed and kind == "missing":
                    code = "lookup_failed"
                expected = dict(start=dict(version=first, methods=["call", "answer"], reads=[32, 16],
                                           history=pin, final=False, result=code),
                                resume=dict(version=second, methods=["get"], reads=[], history=True,
                                            final=not pin, result="lookup_invalid" if pin else
                                            (794 if route == "beta" else 792)))
                assert json.dumps(row, sort_keys=True) == json.dumps(expected, sort_keys=True), key


if __name__ == "__main__":
    assert __debug__
    if sys.argv[1:] == ["--device"]:
        print(json.dumps(dict(arch=platform.machine(), model=Path("/proc/device-tree/model")
                              .read_bytes().rstrip(b"\0").decode()), indent=2))
        sys.exit()
    device = load("device.json")
    assert device["arch"] == "aarch64" and "Thor" in device["model"]
    for fixed, filename in enumerate(["before.json.gz", "after.json.gz"]):
        verify(load(filename), load("control.json"), bool(fixed))
    for fixed, filename in enumerate(["projection-before.json.gz", "projection-after.json.gz"]):
        projections(load(filename), bool(fixed))
    revised = load("recheck.json.gz")
    assert revised == {sdk: {mode: {k: cases[k] for k in ("failed", "incomplete")}
                             for mode, cases in groups.items()}
                       for sdk, groups in load("after.json.gz").items()}
    print("40 projection handoffs per revision, 32 affected handoffs rechecked")
