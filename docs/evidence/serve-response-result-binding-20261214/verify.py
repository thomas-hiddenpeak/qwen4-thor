"""Offline checks for the native run, error-only follow-up and directed upgrades."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from business import terminal
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.examples.project_records import ProjectRecords
from tools.project_tasks import engine, migration, migration_fixtures, protocol, store

RELEASE = HERE.parent / "serve-observer-mov-release-20261213"
PRIOR = HERE.parent / "serve-task-media-upgrade-20261214/records.tar.gz"


def read(path):
    path = HERE / path
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def digest(raw):
    return sha256(raw).hexdigest()


def protocol_hash(files):
    return digest("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode())


def review():
    baseline = read("baseline.json")
    packages = read(RELEASE / "registration/packages.json")
    assert digest(PRIOR.read_bytes()) == baseline["previous_review"]
    with tarfile.open(HERE / "records.tar.gz") as archive, tarfile.open(PRIOR) as old:
        sources = {key: json.load(archive.extractfile(key + ".json"))
                   for key in ("rev780", "fallback", "discovery", "webm", "device", "candidate")}
        for current, stored in (("rev780", "rev780"), ("discovery", "discovery"), ("webm", "candidate")):
            assert sources[current] == json.load(old.extractfile(stored + ".json"))
        diff = archive.extractfile("webm-result.diff").read().decode()
    new = sources["candidate"]
    assert len(new) == 1152 and all(src.keys() == new.keys() for src in sources.values())
    files = {"include/q4t/server/tool_result_contracts.h"} | {
        "src/server/" + x + ".cpp" for x in ("responses_execution", "responses_input",
                                             "responses_state", "tool_result_contracts", "conversation_state")}
    assert {k for k in new if sources["webm"][k] != new[k]} == files
    assert {k for k in new if sources["device"][k] != new[k]} == {"src/server/responses_execution.cpp"}
    assert {k.split("result/", 1)[1] for k in diff.splitlines() if k.startswith("+++ result/")} == files
    for role, label in (("primary", "rev780"), ("fallback", "fallback")):
        row, pkg = baseline["registered"][role], packages[role]
        assert row == dict(package=pkg["manifest_sha256"], binary=pkg["binary"], protocol=pkg["protocol"])
        assert protocol_hash(sources[label]) == pkg["protocol"]
        assert all(sources[label][k] == sources["webm"][k] for k in files)
    for name, label in (("device-build.json", "device"), ("native-build.json", "candidate")):
        native = read(name)
        assert native["native_inputs"] == 1152 and native["protocol"] == protocol_hash(sources[label])
        assert native["registered_engine"] == packages["primary"]["binary"]
        expected = {k: [v, sources[label][k]] for k, v in sources["rev780"].items()
                    if v != sources[label][k]}
        assert native["changed_inputs"] == expected
        assert {Path(k).name for k in expected if k.endswith(".cpp")} <= set(native["recompiled"])
    for k in read("native-build.json")["changed_inputs"]:
        assert digest((ROOT / k).read_bytes()) == new[k], k
    return sources


def check_tasks(sources):
    baseline = read("baseline.json")
    writers = read(ROOT / migration.REGISTRY)["releases"]
    idx, = [i for i, row in enumerate(writers) if row.get("source_commit") == baseline["source_commit"]]
    old = migration_fixtures.archive(idx)
    files = {k: old["pr541/source/" + k] for k in engine.RUNTIME_FILES}
    assert {k: digest(raw) for k, raw in files.items()} == writers[idx]["runtime_sources"]
    assert {k for k in files if (ROOT / k).read_bytes() != files[k]} == {migration.REGISTRY, protocol.REGISTRY}
    assert writers[:-1] == json.loads(files[migration.REGISTRY])["releases"]
    registry = read(ROOT / protocol.REGISTRY)["releases"]
    assert registry[:-3] == json.loads(files[protocol.REGISTRY])["releases"]
    assert registry[-4]["archive_sha256"] == baseline["previous_review"]
    confirmed = read("contracts.json")
    assert confirmed["source_sha256"] == baseline["runtime_digest"] == store.digest(writers[idx]["runtime_sources"])
    assert set(confirmed["tests"]) == {r["release"] for r in registry[-3:]}
    for label, row in zip(("rev780", "discovery", "webm"), registry[-3:], strict=True):
        assert baseline["before"][label] == "protocol_unsupported"
        before = dict(model="qwen3.8-flash-next", template_sha256=registry[-4]["template_sha256"],
                      protocol_sha256=protocol_hash(sources[label]))
        after = dict(before, protocol_sha256=protocol_hash(sources["candidate"]))
        assert protocol.reviewed(before, after) == row
        assert row["archive_sha256"] == digest((HERE / "records.tar.gz").read_bytes())
        tests = confirmed["tests"][row["release"]]
        assert tests.count(" ... ok") == 9 and "Ran 9 tests" in tests and tests.endswith("OK\n")
    upgrade = confirmed["upgrade"]
    assert upgrade["verified_snapshot"] and upgrade["altered_source"] == "runtime_unsupported"
    assert upgrade["repeated_tool_reads"] == 0 and upgrade["explicit_known_result_model_calls"] == 1
    assert {r["before"] for r in upgrade["tasks"].values()} == {
        "REQUEST_UNKNOWN", "TOOL_UNKNOWN", "COMPLETED", "TOOLS_PENDING"}
    assert all(r["before"] == r["after"] for r in upgrade["tasks"].values())


def contracts():
    def names(file, status):
        return set(re.findall(r"^\[" + status + r"\] (\w+)$", (HERE / file).read_text(), re.M))
    before = names("before-tests.log", "FAIL")
    first = names("initial-after-tests.log", "PASS")
    failed = names("initial-after-tests.log", "FAIL")
    after = names("after-tests.log", "PASS")
    assert len(before) == 3 and len(first) == 76 and len(after) == 6
    assert failed == {"responses_optional_function_output_id_uses_pending_owner"}
    assert before | failed <= after and "tool_result_error_param_indexes_the_submitted_input" in after
    assert not names("after-tests.log", "FAIL") and len(first | after) == 80


def business():
    result, lease = read("result.json"), read("lease.json")
    native = read("device-build.json")
    pub = read(RELEASE / "issued.json")["publication"]
    assert result["manifest"] == pub["primary"] and result["registered_engine"] == pub["engine"]
    assert pub["publication_revision"] == result["registered_revision"] == 780
    assert result["starts"] == 1 and result["status"] == "PASS" and result["model_exit"] == 0
    assert result["protected_unchanged"] and result["ports_free"] and pub["desired"] == "STOPPED"
    assert result["engine"] == native["candidate"] and result["protocol"] == native["protocol"]
    samples = [json.loads(x) for x in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {pid for row in samples for pid in row["pids"]} == {result["pid"]} and not samples[-1]["pids"]
    info = result["business"]
    rows = info["requests"]
    assert info["document_reads"] == 1 and info["generations"] == 3
    raw = read("http.json.gz")
    bodies = {k: json.loads(v) for k, v in read("requests.json.gz").items()}
    assert len(rows) == len(raw) == info["public_requests"] == 19
    assert {k for k in rows if rows[k]["method"] == "POST"} == set(bodies)
    foreign = {"other_client", "foreign_items", "foreign_conversation"}
    # The GPU run exposed two inherited offsets. The CPU error-path contract
    # verifies their correction on the one-file successor. Keep raw failures.
    paths = dict(wrong_id="input[2].call_id", wrong_name="input[0].call_id",
                 invalid_output="input[2].output", duplicate="input[0].call_id", ambiguous="items[0].call_id")
    values = {}
    for key, wire in raw.items():
        values[key] = terminal(wire.encode())
        assert digest(wire.encode()) == rows[key]["wire_sha256"]
        assert rows[key]["status"] == (400 if key in paths else 404 if key in foreign else 200)
        assert rows[key]["tenant"] == ("beta" if key in foreign else "alpha")
    for key, param in paths.items():
        assert values[key]["error"]["param"] == param
        assert values[key]["error"]["code"] == ("invalid_tool_output" if key == "invalid_output" else "invalid_request")
    for key in foreign:
        assert values[key]["error"]["code"] == "object_not_found"
    call, = values["call"]["output"]
    assert call["type"] == "function_call" and call["name"] == "read_project_record"
    assert call["namespace"] == "project" and call["status"] == "completed"
    args = json.loads(call["arguments"])
    assert args == dict(path="docs/MODEL.md", start_line=1, line_count=3)
    doc = ProjectRecords(ROOT).read(args)
    expected = dict(title=(ROOT / "docs/MODEL.md").read_text().splitlines()[0], citation=doc["source"]["citation"])
    assert expected["citation"] == "[docs/MODEL.md:L1-L3]"
    assert "call_id" not in bodies["omitted"]["input"][0] and bodies["nullable"]["input"][0]["call_id"] is None
    assert bodies["count_explicit"]["input"][0]["call_id"] == call["call_id"]
    assert {values["count_" + k]["input_tokens"] for k in ("explicit", "omitted", "nullable")} == {562}
    for key, mime in (("omitted", "application/json"), ("nullable", "text/event-stream")):
        assert rows[key]["media"].startswith(mime)
        assert bodies[key]["previous_response_id"] == values["call"]["id"]
        assert bodies[key]["input"] == bodies["count_" + key]["input"]
        assert json.loads(bodies[key]["input"][0]["output"]) == doc
        assert values[key]["status"] == "completed"
        message, = values[key]["output"]
        assert json.loads(message["content"][0]["text"]) == expected
        assert rows[key + "_items"]["path"] == "/responses/" + values[key]["id"] + "/input_items"
        output, = [x for x in values[key + "_items"]["data"] if x["type"] == "function_call_output"]
        assert output["call_id"] == call["call_id"] and json.loads(output["output"]) == doc
    history = values["history"]["data"]
    assert len(history) == 4 and history[2:] == values["unique"]["data"]
    assert [item["call_id"] for item in history] == ["read_project", "read_release", "read_release", "read_project"]
    sdk = read("sdk.json")
    assert set(sdk) == {"python-2.8.1", "python-2.33.0", "python-3.42.1", "python-3.55.1",
                        "node-6.34.0", "node-7.47.0"}
    assert all(row == dict(call=call["call_id"], omitted=expected, nullable=expected) for row in sdk.values())


if __name__ == "__main__":
    check_tasks(review())
    contracts()
    business()
    print("Verified 80 native cases, one strict lease, 19 TLS exchanges, 6 SDKs and 3 directed task upgrades.")
