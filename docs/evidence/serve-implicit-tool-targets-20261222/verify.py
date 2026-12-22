"""Verify recovery of caller-recorded tool targets on the two standalone readers."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "serve-original-tool-feedback-20261222"
PREVIOUS = runpy.run_path(str(PRIOR / "verify.py"))
BASE = PREVIOUS["BASE"]
DATA = HERE / "observed.json.gz"


def samples():
    source = BASE["cases"]()
    # The historical abbreviated docs projection omits reasoning.context.
    # Use the same complete parent as the preceding feedback regression.
    parent = PREVIOUS["feedback"](source)["rows"]["append-docs"]["source"]
    source["rows"]["append/docs"]["source"] = parent
    rows = {}

    def add(label, original):
        case = deepcopy(source["rows"][original])
        items = case["body"]["items" if case["mode"] == "append" else "input"]
        case["targets"] = dict(call_ids=[item["call_id"] for item in items])
        rows[label] = case
        return case, items

    # All variants start after loss of the POST response or receipt.
    for mode in ("get", "key"):
        for label in ("absent", "null", "reference", "wrong", "tamper", "hidden", "parent"):
            case, (item,) = add(mode + "-" + label, "release/" + mode)
            key = item.pop("call_id")
            if label == "null":
                item["call_id"] = None
            if label == "reference":
                saved = dict(item, id="result", status="completed", call_id=key)
                case["targets"]["stored_items"] = [saved]
                case["body"]["input"] = [dict(type="item_reference", id=saved["id"])]
            if label == "parent":
                case["reply"]["previous_response_id"] = "resp_other"
                case["expected"] = "protocol"
            if label in ("wrong", "tamper", "hidden"):
                if label == "wrong":
                    case["targets"]["call_ids"] = ["different"]
                if label == "tamper":
                    item["output"] += " "
                if label == "hidden":
                    for field in ("request", "resource"):
                        case["source"][field]["previous_response_id"] = "prior"
                case["expected"] = "local"

    for name in ("docs", "program", "parallel"):
        case, items = add(name, "append/" + name)
        del items[-1]["call_id"]
        wrong = deepcopy(case)
        wrong["reply"]["data"][-1]["call_id"] = "another"
        wrong["expected"] = "binding"
        rows[name + "-resolved-elsewhere"] = wrong

    # An instructions-only original still inherits outstanding candidates.
    case, items = add("instructions", "append/parallel")
    del items[-1]["call_id"]
    source_call = case["source"]
    del source_call["request"]["input"]
    source_call["request"]["instructions"] = source_call["resource"]["instructions"] = "go"
    old = dict(source_call["resource"]["output"][0], id="earlier", call_id="prior")
    source_call["history"]["inherited"]["items"].append(old)
    case["expected"] = "binding"
    settled = deepcopy(case)
    settled["source"]["history"]["inherited"]["items"].append(
        dict(type="function_call_output", id="earlier_result", output="1", call_id="prior"))
    rows["instructions-settled"] = dict(settled, expected="receipt")

    # The resource call already owns this item ID. The page alone is well formed.
    overlap = deepcopy(rows["docs"])
    used = overlap["source"]["resource"]["output"][0]["id"]
    overlap["reply"].update(first_id=used, last_id=used)
    overlap["reply"]["data"][0]["id"] = used
    rows["overlap"] = dict(overlap, expected="binding")

    # Exercise the recovery entry point directly, independently of local verification.
    for field in ("call_ids", "stored_items", "resolved_items"):
        case, _ = add("local-" + field, "release/key")
        case["body"][field] = ["private-fixture"]
        case.update(raw_lookup=True, expected="local")

    case, items = add("selector", "append/video")
    for item, returned, fn in zip(items, case["reply"]["data"],
                                  reversed(case["source"]["resource"]["output"]), strict=True):
        assert item.pop("call_id") == fn["call_id"]
        item["name"] = returned["name"] = fn["name"]
    case, items = add("ambiguous", "append/parallel")
    del items[0]["call_id"]
    case["expected"] = "binding"
    case, items = add("stored", "append/docs")
    saved = deepcopy(case["reply"]["data"])
    case["targets"]["stored_items"] = saved
    items[0].update(id=saved[0]["id"], call_id=None)
    other = deepcopy(case)
    other["reply"]["data"][0]["call_id"] = "replaced"
    rows["stored-changed"] = dict(other, expected="protocol")
    return dict(rows=rows, capabilities=source["capabilities"])


def collect(work, sdk, packs, data):
    for side, pack in packs.items():
        for f, digest in pack["files"].items():
            assert sha256((work / side / f).read_bytes()).hexdigest() == digest
            if side == "new":
                assert sha256((HERE.parents[2] / f).read_bytes()).hexdigest() == digest
    # Retain the previous readers' refusal even for a valid implicit submission.
    valid = {k: v for k, v in data["rows"].items() if v["expected"] in ("answer", "receipt")}
    blocked = PREVIOUS["old_readers"](work / "old", dict(rows=valid))
    payload = json.dumps(data).encode()

    def run(version):
        cmd = ([sdk[version], "-IB", HERE / "client.py", work / "new"] if version.startswith("python-")
               else ["node", HERE / "client.mjs", work / "new", sdk[version]])
        return json.loads(subprocess.check_output(cmd, input=payload, timeout=45))

    with ThreadPoolExecutor(max_workers=3) as pool:
        versions = BASE["VERSIONS"]
        return dict(blocked=blocked, new=dict(zip(versions, pool.map(run, versions), strict=True)),
                    archives={k: p["final_archive_sha256"] for k, p in packs.items()})


def main():
    data = samples()
    packs = {k: json.loads((p / "readback.json").read_bytes()) for k, p in (("old", PRIOR), ("new", HERE))}
    old, new = packs.values()
    assert old["final_archive_sha256"] == new["previous_archive_sha256"] != new["final_archive_sha256"]
    assert old["files"].keys() == new["files"].keys() and len(new["files"]) == 8
    assert sorted(k for k, v in new["files"].items() if v != old["files"][k]) == new["changed"] == [
        "tools/serve_responses/stream_client." + ext for ext in ("d.mts", "mjs", "py")]
    collect_now = len(sys.argv) == 3
    if collect_now:
        records = collect(Path(sys.argv[2]), json.loads(Path(sys.argv[1]).read_bytes()), packs, data)
    else:
        records = json.loads(gzip.decompress(DATA.read_bytes()))
    assert records["archives"] == {k: p["final_archive_sha256"] for k, p in packs.items()}
    valid = [k for k, v in data["rows"].items() if v["expected"] in ("answer", "receipt")]
    assert records["blocked"] == dict(python=valid, node=valid)
    cases = {("beta-" if b else "") + name: (row, b) for name, row in data["rows"].items()
             for b in ([False] if row["mode"] == "append" else [False, True])}
    counts, reads = Counter(), Counter()
    for version in BASE["VERSIONS"]:
        run = records["new"][version]
        assert run["version"] == version.split("-")[1]
        for mode in (["node"] if version.startswith("node-") else ["sync", "async_"]):
            assert run[mode].keys() == cases.keys()
            for label, (row, beta) in cases.items():
                stage, sent, value = run[mode][label]
                assert stage == row["expected"], (version, mode, label, stage, row["expected"])
                counts[stage] += 1
                check = BASE["expected_operation"](label, row, beta, version)[1:]
                assert json.dumps(sent, sort_keys=True) == json.dumps(check, sort_keys=True), label
                if sent:
                    reads[sent[0][0]] += 1
                expected = (row["answer"] if stage == "answer" else row["targets"]["call_ids"]
                            if stage == "receipt" else None)
                assert json.dumps(value, sort_keys=True) == json.dumps(expected, sort_keys=True)
    print("Prior refused", len(valid), "per reader. New", sum(counts.values()), dict(counts), dict(reads))
    assert counts == dict(answer=120, local=180, receipt=60, binding=60, protocol=50)
    assert reads == dict(GET=80, POST=210)
    if collect_now:
        DATA.write_bytes(gzip.compress(json.dumps(records, sort_keys=True, separators=(",", ":")).encode(), mtime=0))


if __name__ == "__main__":
    main()
