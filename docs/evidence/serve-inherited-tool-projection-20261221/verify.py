"""Verify catalog bindings, SDK cursor states, rollback and local result checks."""
from collections import Counter
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
import cases

SDK = {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1", "node-6.34.0", "node-7.47.0"}
ECHO = "Response client tool declaration differs from request"
DISCOVERY = "Discovery differs from deferred declarations"
ARGS = "Function arguments differ from declaration"
RESULT = "Tool result differs from declaration"


def read(name):
    raw = (here/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


def plans():
    root = here.parent / "serve-mcp-mixed-resume-20261221"
    previous = json.loads((root/"after-link.json").read_bytes())
    sources = gzip.decompress((root/"sources.json.gz").read_bytes())
    assert len(json.loads(sources)) == 1157 and sha256(sources).hexdigest() == previous["manifest"]
    link = read("host-link.json")
    assert all(link[k] == previous[k] for k in ("manifest","engine","linked"))
    assert len(link["linked"]) == 14 and len(link["binary"]) == 64
    assert link["inputs"] == {"probe.cpp":sha256((here/"probe.cpp").read_bytes()).hexdigest()}
    rejected = read("rejected.json")
    assert rejected["returncode"] == 3 and "annotation must be string" in rejected["error"]
    native = read("native.json.gz")
    assert len(native) == 168
    counts = Counter()
    for case in cases.rows():
        key,mode,_ = case["name"].split(":")
        entry = native[case["name"]]
        row = entry["output"]
        assert entry["sha256"] == sha256(json.dumps(case).encode()).hexdigest()
        assert case["name"] == row["name"] and case["beta"] == row["beta"]
        original = cases.child(row["initial"])
        assert original["name"] == "lookup" and original["output_schema"] == {"type":"string"}
        assert original["strict"] == (key not in ("advisory","open","nested-open","incomplete"))
        if mode in ("deferred","group"):
            assert cases.child(row["discovered"]) == original and row["active"] == [row["initial"][-1]]
            counts["deferred"] += 1
        elif mode == "plain":
            assert row["active"] == row["initial"]
            counts["plain"] += 1
        else:
            active = cases.child(row["active"])
            assert active["parameters"]["required"] == ["row"] and active["output_schema"] == {"type":"integer"}
            counts["replaced"] += 1
    assert counts == dict(plain=24, deferred=48, replaced=96)
    return native


LATE = "Missing original tool declaration"
CONFLICT = "Tool call conflicts with the request"


def state(case, version):
    prior = version == "previous"
    name,tag = case["name"].split("/")
    key = name.split(":")[0]
    if tag in ("unknown", "inactive"):
        return CONFLICT if version == "verified" else LATE
    if prior:
        if tag == "initial-flipped" and key in ("closed","empty","incomplete","null","null-flag","optional","ref","shared"):
            return "accepted"
        if tag == "discovered-description" or (tag == "discovered-omission" and
                key in ("closed","incomplete","open","nested-open")):
            return "accepted"
        if tag == "discovered-flipped":
            if key == "incomplete":
                return ARGS  # The wrong projection made q mandatory.
            if key in ("closed","empty","null","null-flag","optional","ref","shared"):
                return "accepted"
        if tag == "discovered-reordered":
            return DISCOVERY
    if case["valid"]:
        return "accepted"
    if tag == "wrong-result":
        return RESULT
    if tag == "stale-arguments":
        return ARGS
    return DISCOVERY if tag.startswith("discovered-") else ECHO


def sdk(record, fixtures, simulated, version):
    assert set(record) == SDK and len(simulated) == 440
    counts = Counter()
    for sdk_tag,readers in record.items():
        assert set(readers) == ({"node"} if sdk_tag.startswith("node") else {"sync","asynchronous"})
        for suite in readers.values():
            assert suite.keys() == simulated.keys()
            for name,item in simulated.items():
                case = fixtures[name.rsplit("/",1)[0]]
                error = state(case,version)
                valid = error in ("accepted",RESULT,LATE)
                mode = item["mode"]
                reads = [mode != "get"]
                if mode == "lookup" and error != ECHO:
                    reads.append(False)
                outcome = "delivered" if error == "accepted" else (
                    "output/" + error if error in (RESULT,LATE) else "read/" + error)
                terminal = valid and mode in ("stream","numeric")
                at = item["last"] if terminal else item["after"]
                if not terminal and mode in ("stream","lookup") and error != ECHO:
                    at = 1
                assert suite[name] == [reads,outcome,terminal,at], (version,sdk_tag,name,suite[name])
                counts[case["valid"],error == "accepted"] += 1
    assert counts == ({(True,True):800,(True,False):240,(False,True):880,(False,False):2480}
                      if version == "previous" else {(True,True):1040,(False,False):3360})


def main():
    delivery = read("readback.json")
    assert set(delivery["changed"]) == {"tools/serve_responses/stream_client."+k for k in ("py","mjs")}
    assert len(delivery["files"]) == 8 and delivery["previous_archive_sha256"] != delivery["final_archive_sha256"]
    native = plans()
    fixtures = {case["name"]:case for case in cases.fixtures(native)}
    assert len(fixtures) == 1476 and sum(c["valid"] for c in fixtures.values()) == 306
    simulated = dict(cases.sdk_cases(native))
    for version in ("previous", "first", "verified"):
        data = read(version+".json.gz")
        assert set(data["direct"]) == {"python","node"}
        for suite in data["direct"].values():
            counts = Counter()
            assert suite.keys() == fixtures.keys()
            for name,case in fixtures.items():
                error = state(case,version)
                assert suite[name] == ["accepted" if error in (RESULT,LATE) else error,error], name
                counts[case["valid"],error == "accepted"] += 1
            assert counts == ({(True,True):286,(True,False):20,(False,True):204,(False,False):966}
                              if version == "previous" else {(True,True):306,(False,False):1170})
        sdk(data["sdk"],fixtures,simulated,version)
    units = read("units.json")
    assert units["summary"] == {"python":{"exit_code":0,"tests":370},"node":{"exit_code":0,"tests":360}}
    assert units["python"][-1] == "OK" and "ℹ fail 0" in units["node"]
    print("168 native plans, 1476 cases per language, 4400 SDK checks per version, "
          "880 false acceptances and 240 false rejections corrected, 560 late rejections moved to read, 730 tests")


if __name__ == "__main__":
    main()
