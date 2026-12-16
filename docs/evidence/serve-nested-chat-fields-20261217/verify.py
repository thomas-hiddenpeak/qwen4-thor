"""Verify fixed request hashes, native decisions and focused unit results offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import bounds
import matrix
import schema
from tools.serve_protocol import cases


def load(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def verify_probe(d):
    probe = json.loads((HERE.parent/"serve-candidate-inputs-20261217/probe-build.json").read_bytes())
    server = json.loads((HERE.parent/"serve-dense-json-admission-20261217/native.json").read_bytes())
    assert probe["sha256"] == d["probe"] and probe["inputs"] == server["sources"] == 1156
    assert probe["source_manifest"] == server["source_manifest"]
    assert probe["linked"]["libq4t_server.a"] == server["server"]
    assert probe["test_sources"]["probe.cpp"] == sha256(
        (ROOT/"tools/serve_protocol/contract_probe.cpp").read_bytes()).hexdigest()


def verify_requests(d):
    yes = set("""ok empty equal enum-null recursive ref-escape ref-percent ref-empty-token
                ref-array depth10 ref-and-any coercion""".split())
    exceptions = set("""none empty disabled-legacy open-neighbor no-parameters
                       optional-json null-json advisory null-tool""".split())
    accepted = checks = missed = rejected = 0
    rows = dict(schema.fixtures())
    assert len(rows) == 270 and rows.keys() == d["original"].keys() == d["corrected"].keys()
    assert d["receipt"].keys() == {k for k in rows if k.startswith("chat-")}
    for key, item in rows.items():
        kind, group, label = key.split("-", 2)
        before, after = d["original"][key], d["corrected"][key]
        assert before["sha"] == after["sha"] == sha256(item["raw"].encode()).hexdigest()
        assert before["native"] == after["native"]
        valid = label in (exceptions if group == "scope" else yes)
        assert valid == after["native"]["accepted"]
        if not valid:
            error = after["native"]["response"]["error"]
            assert error["param"] and error["code"] == "invalid_request"
        keys = {"bundle", "openapi"}
        if kind == "chat":
            keys.update(("chat","vision"))
            assert d["receipt"][key] == dict(openapi=valid, bundle=valid, preflight=False)
        assert before["paths"].keys() == after["paths"].keys() == keys
        old = {(value is None) for value in before["paths"].values()}
        assert len(old) == 1
        assert all((value is None) == valid for value in after["paths"].values())
        checks += len(keys)
        accepted += valid
        missed += not valid and True in old
        rejected += valid and False in old
    assert (checks, accepted, missed, rejected) == (810,90,164,2)
    for name, node in bounds.examples():
        row = d["bounds"][name]
        assert row["sha"] == sha256(bounds.encode(node).encode()).hexdigest()
        assert (row["companion"] is None) == row["native"]["accepted"] == d["public"][name] == name.endswith("-limit")
    assert len(d["public"]) == len(d["bounds"]) == 8


def verify_nested(nested):
    rows = dict(matrix.fixtures())
    assert len(rows) == 394 and rows.keys() == nested.keys()
    deferred = set()
    for key, row in nested.items():
        assert row["sha"] == sha256(rows[key]["raw"].encode()).hexdigest()
        assert len(row["paths"]) == (4 if key.startswith("chat-") else 2)
        if not all((path is None) == row["native"]["accepted"] for path in row["paths"].values()):
            assert all(path is None for path in row["paths"].values())
            assert row["native"]["response"]["error"]["message"] == "Audio history must be resolved before rendering"
            deferred.add(key)
    assert deferred == {p+"-"+s for p in ("chat","preflight") for s in ("assistant-audio","partial-1","partial-24")}

    build = json.loads((HERE/"audio-build.json").read_bytes())
    probe = json.loads((HERE.parent/"serve-candidate-inputs-20261217/probe-build.json").read_bytes())
    assert build["linked"] == probe["linked"] and build["source_manifest"] == probe["source_manifest"]
    assert build["test_sources"] == {"audio.cpp":sha256((HERE/"audio.cpp").read_bytes()).hexdigest()}
    resolved = json.loads((HERE/"resolved.json").read_bytes())
    assert resolved.keys() == deferred
    for key, row in resolved.items():
        assert row["sha"] == nested[key]["sha"] and (row["http_status"], row["code"]) == (404, "audio_not_found")
        body = json.loads(rows[key]["raw"])
        normalized = body.get("request",body)
        message, = [m for m in normalized["messages"] if m.get("audio")]
        assert message.pop("audio") == {"id":"audio_1"}
        transcript = "Meeting at three."
        message["content"] = (message["content"]+"\n" if message.get("content") else "") + transcript
        assert normalized == row["normalized"]
        rendered = message["content"] + ("\n\nno" if message.get("refusal") else "")
        assert row["prompt"].count(transcript) == 1 and rendered+"<|im_end|>" in row["prompt"]
        assert row["prompt"] == resolved[key.replace("preflight-","chat-")]["prompt"]


def verify_suites(probe):
    tests = load("tests.json.gz")
    focused = tests["scoped"]
    summary = focused["result"]
    selection = (HERE/"selection.txt").read_bytes()
    assert summary["selection"]["sha256"] == sha256(selection).hexdigest()
    assert summary["passed"] and not summary["failures"] and summary["probe_sha256"] == probe
    assert (summary["cases"],summary["accepted"],summary["rejected"]) == (55,42,13)
    current = {c["id"]:c for c in cases.cases()}
    assert focused["cases"] == [current[key] for key in selection.decode().splitlines()]
    assert len(focused["cases"]) == len(focused["comparisons"]) == 55
    for source, actual in zip(focused["cases"],focused["comparisons"],strict=True):
        assert actual["passed"] and actual["id"] == source["id"]
        assert actual["native"]["accepted"] == source["expected"]
        if source["shape_expected"] is not None:
            assert actual["shape_accepted"] == source["shape_expected"]
    for key in ("legacy-strict-open-schema","strict-compiles-schema","strict-all-required"):
        assert current[key]["shape_expected"] is False
    assert tests["commands"].keys() == tests["logs"].keys() == tests["exits"].keys()
    assert not any(tests["exits"].values()) and not tests["logs"]["build_contract.py"]
    counts = {"tools.ci.test_check_change":32, "test_candidate_inputs.py":10,
              "test_generation_schema.py":9, "test_file_inputs.py":4, "test_chat_audio.py":9,
              "test_stored_history.py":14, "test_history_association.py":22}
    assert sum(counts.values()) == 100
    for name, n in counts.items():
        log = tests["logs"][name]
        assert f"Ran {n} tests" in log and log.strip().endswith("OK")


if __name__ == "__main__":
    data = load("observations.json.gz")
    verify_probe(data)
    verify_requests(data)
    verify_nested(data["nested"])
    verify_suites(data["probe"])
    print("PASS 270 requests, 810 comparisons, 405 receipt checks, 8 limits, 55 regressions, 100 tests")
    print("Nested message survey: 388 direct, 6 resolved with native store, 6 cross-tenant denials")
