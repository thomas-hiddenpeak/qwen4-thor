"""Verify local planners, retained reader decisions, cursor positions and SDK receipts."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ordering
import boundary
import cases
import edges

SDK = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1", "node-6.34.0", "node-7.47.0"}
ERROR = "Function arguments differ from declaration"


def read(file):
    data = (HERE / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith(".gz") else data)


def planners():
    prior = HERE.parent / "serve-mcp-mixed-resume-20261221"
    base = json.loads((prior / "after-link.json").read_bytes())
    manifest = gzip.decompress((prior / "sources.json.gz").read_bytes())
    assert len(json.loads(manifest)) == 1157 and sha256(manifest).hexdigest() == base["manifest"]
    native = read("native.json.gz")
    for link, probe, key, rows, size, valid in (
            ("after-link.json", "probe.cpp", "plans", cases.rows(), 296, 198),
            ("host-link.json", "extra.cpp", "additional", edges.rows(), 96, 58)):
        pins = read(link)
        assert all(pins[k] == base[k] for k in ("manifest", "linked", "engine"))
        assert len(pins["linked"]) == 14 and len(pins["binary"]) == 64
        assert pins["inputs"] == {probe: sha256((HERE / probe).read_bytes()).hexdigest()}
        assert len(native[key]) == size
        assert sum(entry["output"]["accepted"] for entry in native[key]) == valid
        for item, entry in zip(rows, native[key], strict=True):
            row = entry["output"]
            assert entry["sha256"] == sha256(json.dumps(item).encode()).hexdigest()
            assert (item["name"], item["beta"]) == (row["name"], row["beta"])
            assert not row["strict"] and (row["active"] or row["accepted"])
            yield item["name"], row["accepted"], key


def check_sdk(inputs, records, expected, *, project=False):
    assert set(records) == SDK
    counts = Counter()
    for tag, clients in records.items():
        assert set(clients) == ({"node"} if tag.startswith("node") else {"sync", "asynchronous"})
        for suite in clients.values():
            assert suite.keys() == inputs.keys()
            for name, item in inputs.items():
                mode = item["mode"]
                valid = project or expected[name.split("/")[0]]
                state = ("dispatch" if "result" in item else "answer") if project else (
                    "delivered" if valid else ERROR)
                reads = [True, False] if mode == "lookup" else [mode not in ("get", "key-json")]
                terminal = mode in ("numeric", "stream") and valid
                position = None
                if terminal:
                    position = 17 if project else item["last"]
                elif mode in ("lookup", "stream"):
                    position = 1
                elif mode == "numeric":
                    position = item["after"]
                assert suite[name] == [reads, state, terminal, position], (tag, name)
                counts[state] += 1
    return counts


def check_review():
    report = read("review.json.gz")
    assert report["initial_archive"] == "b2baafc7f3805df923c0ab484e63c60f932f853987c270d1699eb452526a48e8"
    truth = {}
    for item, entry in zip(boundary.rows(), report["native"], strict=True):
        row = entry["output"]
        assert entry["sha256"] == sha256(json.dumps(item).encode()).hexdigest()
        assert (item["name"], item["beta"]) == (row["name"], row["beta"])
        truth[item["name"]] = row["accepted"]
    assert len(truth) == 64 and sum(truth.values()) == 40
    for stage in ("initial", "final"):
        part = report[stage]
        initial = stage == "initial"
        assert set(part["direct"]) == {"python", "node"}
        for lang, suite in part["direct"].items():
            assert suite.keys() == truth.keys()
            differences = Counter()
            for name, valid in truth.items():
                accepted = suite[name][0][0] == "delivered"
                state = "delivered" if accepted else ERROR
                assert suite[name] == [[state, False, None], [state, accepted, 6 if accepted else 5]]
                if accepted != valid:
                    differences[accepted] += 2
            assert differences == ({True: 24, False: 36 if lang == "python" else 44} if initial else {})
        expected = dict.fromkeys(truth, True) if initial else truth
        results = check_sdk(boundary.sdk_cases(), part["sdk"], expected)
        assert results == ({"delivered": 240} if initial else {ERROR: 120, "delivered": 120})


def check_order():
    data = read("ordering.json.gz")
    assert data["initial_archive"] == "7cd56b397f7f2390ec88499056bad405c0af028121abe9d16c5d8d4754adb3dc"
    truth = {}
    for case, entry in zip(ordering.rows(), data["native"], strict=True):
        assert entry["sha256"] == sha256(json.dumps(case).encode()).hexdigest()
        row = entry["output"]
        assert (case["name"], case["beta"]) == (row["name"], row["beta"])
        truth[row["name"]] = row["accepted"]
    assert len(truth) == 48 and sum(truth.values()) == 32
    inputs = ordering.sdk_cases()
    assert check_sdk(inputs, data["initial"], dict.fromkeys(truth, True)) == {"delivered": 1760}
    assert check_sdk(inputs, data["final"], truth) == {ERROR: 600, "delivered": 1160}


def check_cuts():
    record = read("cuts.json.gz")
    assert record["initial_archive"] == "df1be8a1053fcf9c031a53042007bfcb05bf3f6c891abdd6ea14b7ccc2ec92d6"
    cases = ordering.cuts()
    truth = {row["output"]["name"]:row["output"]["accepted"] for row in read("ordering.json.gz")["native"]}
    assert len(cases) == 368
    for stage in ("initial", "final"):
        assert set(record[stage]) == SDK
        counts = Counter()
        for tag, languages in record[stage].items():
            assert set(languages) == ({"node"} if tag.startswith("node") else {"sync", "asynchronous"})
            for suite in languages.values():
                assert suite.keys() == cases.keys()
                for name, item in cases.items():
                    after = item["after"]
                    valid = truth[name.split("/")[0]]
                    lost = not valid and after >= item["hosted_done"]
                    missed = stage == "initial" and not valid and not lost and after > item["first"]
                    delivered = valid or lost or missed
                    lookup = item["mode"] == "lookup"
                    terminal = delivered and not lookup
                    # in_progress (sequence 1) itself can still be checkpointed.
                    position = item["last"] if terminal else max(after, 1)
                    assert suite[name] == [[True, False] if lookup else [True], "delivered" if delivered else ERROR,
                                           terminal, position], name
                    counts["valid" if valid else "unknown" if lost else "missed" if missed else "blocked"] += 1
        assert counts == Counter(valid=2760, unknown=240, missed=240 if stage == "initial" else 0,
                              blocked=440 if stage == "initial" else 680)


def verify():
    check_cuts()
    check_order()
    check_review()
    delivery = read("readback.json")
    assert len(delivery["files"]) == 8
    assert set(delivery["changed"]) == {"tools/serve_responses/stream_client." + k for k in ("py", "mjs")}
    assert delivery["previous_archive_sha256"] != delivery["final_archive_sha256"]
    plans = list(planners())
    truth = {name: accepted for name, accepted, _ in plans}
    assert len(truth) == 392 and sum(truth.values()) == 256
    previous, current = read("previous.json.gz"), read("verified.json.gz")
    interim = read("intermediate.json.gz")
    fixtures = cases.sdk_cases()
    old = {name: not name.startswith(("completion-", "fallback-")) for name in truth}
    assert Counter((old[k], truth[k]) for k in truth) == {
        (True, True): 232, (True, False): 132, (False, True): 24, (False, False): 4}
    for part, valid in ((previous, old), (current, truth)):
        assert set(part["direct"]) == {"python", "node"}
        for group in part["direct"].values():
            assert group.keys() == truth.keys()
            for name, _, key in plans:
                ok = valid[name]
                state = "delivered" if ok else ERROR
                result = [[state, False, None], [state, ok, 6 if ok else 1], [state, ok, 6 if ok else 5]]
                assert group[name] == (result if key == "plans" else result[-1:]), name
        outcomes = check_sdk(fixtures, part["sdk"], valid)
        assert outcomes == ({"delivered": 2640} if part is previous else {"delivered": 1560, ERROR: 1080})
    for lang in ("python", "node"):
        stage = interim["checks"][lang]
        assert stage.keys() == {name for name, _, key in plans if key == "additional" and old[name]}
        assert sum(truth[name] and result[0] == ERROR for name, result in stage.items()) == 14
    assert check_sdk(cases.project_cases(), current["project"], {}, project=True) == {"dispatch": 20, "answer": 60}
    unit = read("units.json")
    assert unit["final"] == {"python": {"exit_code": 0, "tests": 367}, "node": {"exit_code": 0, "tests": 357}}
    assert unit["python"][-1] == "OK" and "ℹ fail 0" in unit["node"]
    print("392 native plans, 1968 direct checks per version, 2640 SDK checks per version, "
          "1080 corrected deliveries, 80 project replays, 724 targeted tests, 64 more native plans, 256 direct and 240 SDK review cases, "
          "48 order plans and 1760 additional SDK checks, "
          "3680 suffix checks per candidate including 240 with unknown ordering")


if __name__ == "__main__":
    verify()
