"""Check every boundary, observed terminal, SDK route and published table."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parents[2])]
from scenarios import base, scenarios, indexed, review
from tools.serve_audit import sdk_recovery_matrix as index, stored_write_matrix as recovery


def load(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)


def verify():
    delivery = load(here/"readback.json")
    assert len(delivery["files"]) == 8
    assert set(delivery["changed"]) == {"tools/serve_responses/stream_client." + ext
                                        for ext in ("py","mjs","d.mts")}
    old = load(here.parent/"serve-inherited-tool-projection-20261221/readback.json")
    assert delivery["previous_archive_sha256"] == old["final_archive_sha256"]
    assert set(delivery["changed"]) == {k for k,v in old["files"].items() if delivery["files"][k] != v}
    original = load(base/"cuts.json.gz")["final"]
    native = {r["output"]["name"]:r["output"]["accepted"]
              for r in load(base/"ordering.json.gz")["native"]}
    cases = scenarios()
    selected = indexed()
    assert len(cases) == 388 and len(selected) == 16
    traces = load(here/"indexed.json.gz")
    results = load(here/"sdk.json.gz")
    assert results.keys() == original.keys() == traces.keys() == set(recovery.sdk_index(here.parent))
    errors = {
        "gap": "Unexpected response event sequence",
        "suffix": "Unexpected response event sequence",
        "other-id": "Response ID changed in stream",
        "late": "Event after terminal response",
        "cut": "Stream ended before a terminal response",
        "short": "Replay conflicts with saved position",
        "call": "Replay differs from observed terminal",
        "arguments": "Replay differs from observed terminal",
    }
    counts = Counter()
    for sdk, readers in results.items():
        assert readers.keys() == original[sdk].keys() == traces[sdk].keys()
        for mode, suite in readers.items():
            subset = traces[sdk][mode]
            assert suite.keys() == cases.keys() and subset.keys() == selected.keys()
            for name, case in cases.items():
                prior, full = suite[name]
                key = name.partition("/")[0]
                if "/" in name:
                    assert prior == original[sdk][mode][name]
                    valid = native[key]
                    expected = "delivered" if valid else "Function arguments differ from declaration"
                    counts["valid" if valid else "recovered" if prior[1]=="delivered" else "blocked"] += 1
                else:
                    assert prior == [[True],"delivered",True,case["after"]+1]
                    if name.startswith("project-"):
                        expected = "delivered"
                        counts["project"] += 1
                    else:
                        expected = errors[name.removeprefix("invalid-").rsplit("-",1)[0]]
                        counts["altered"] += 1
                assert full == [[True],expected,*prior[2:]], (sdk,mode,name,full)
                if key in selected and case["mode"]=="numeric" and case["after"]==selected[key]["after"]:
                    assert subset[key][:2] == [prior,full]
                    counts["indexed"] += 1
    assert counts == dict(valid=2760, recovered=240, blocked=680, project=40, altered=160, indexed=160)
    probes = review()
    assert len(probes) == 18
    controls = load(here/"review.json.gz")
    assert controls["original_sha256"] == "1a46fe425e940fac9b8724401a9de4a2fedb085b19259350e8437399defc17df"
    for stage in ("first", "final"):
        assert controls[stage].keys() == results.keys()
        counts = Counter()
        for sdk, readers in controls[stage].items():
            assert readers.keys() == results[sdk].keys()
            for suite in readers.values():
                assert suite.keys() == probes.keys()
                for name, case in probes.items():
                    terminal = case["after"] is not None
                    position = 30 if terminal else 2
                    before = "delivered" if terminal else "Stream ended before a terminal response"
                    reason = "delivered"
                    if stage == "final":
                        if name.startswith("other-"):
                            reason = "Replay changed response identity"
                        elif name.startswith(("no-events-", "projected-")):
                            reason = "Missing tool event"
                        elif name.startswith("shifted-"):
                            reason = "Replay conflicts with saved progress"
                    assert suite[name] == [[[True],state,terminal,position] for state in (before,reason)]
                    counts[reason == "delivered"] += 1
        assert counts == ({True:180} if stage=="first" else {True:40, False:140})
    current = index.build()
    assert (here/"sdk.csv").read_bytes() == current.encode()
    report = index.summary(current)
    assert (report["observations"],report["beta_observations"],report["with_observations"],
            report["single_attempt_only"]) == (4884,692,846,120)
    tests = load(here/"units.json")
    assert tests["summary"] == {"python":{"exit_code":0,"tests":373},"node":{"exit_code":0,"tests":363}}
    assert tests["python"][-1] == "OK" and "ℹ fail 0" in tests["node"]
    print("3880 paired checks including 240 recovered, 40 project replays and 160 altered streams, "
          "4884 recovery observations, 736 reader tests, 140 review cases corrected")


if __name__=="__main__":
    verify()
