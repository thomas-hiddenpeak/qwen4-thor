"""Offline verification of two exact protocol transitions and one runtime upgrade."""
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.project_tasks import budget, engine, migration, migration_fixtures, protocol, store
from tools.project_tasks.live_worker import QUESTION

DISCOVERY = HERE.parent / "serve-model-discovery-20261214"
WEBM = HERE.parent / "serve-webm-timeline-20261214"
ISSUED = HERE.parent / "serve-observer-mov-release-20261213"
MODEL = "qwen3.8-flash-next"


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def sha(data):
    return sha256(data).hexdigest()


def verify_sources():
    baseline = read(HERE / "baseline.json")
    published = read(ISSUED / "registration/packages.json")["primary"]
    discovery, webm = read(DISCOVERY / "native-build.json"), read(WEBM / "native.json")
    assert sha((DISCOVERY / "records.tar.gz").read_bytes()) == baseline["previous_review"]
    with tarfile.open(HERE / "records.tar.gz") as data:
        a, b, c = (json.load(data.extractfile(name + ".json"))
                   for name in ("rev780", "discovery", "candidate"))
    assert len(a) == 1152 and a.keys() == b.keys() == c.keys()
    assert {k: [a[k], b[k]] for k in a if a[k] != b[k]} == discovery["changed_inputs"]
    assert {k: [a[k], c[k]] for k in a if a[k] != c[k]} == webm["changed_inputs"]
    assert {k for k in b if b[k] != c[k]} == {
        "src/server/file_video.cpp", "src/server/file_video_container.h", "src/server/file_video_worker.cpp"}
    assert all(sha((ROOT / k).read_bytes()) == c[k] for k in webm["changed_inputs"])
    expected = {"rev780": (published["binary"], published["protocol"]),
                "discovery": (discovery["candidate"], discovery["protocol"]),
                "candidate": (webm["candidate_engine"], webm["candidate_protocol"])}
    for label, files in zip(expected, (a, b, c), strict=True):
        assert sha("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode()) == expected[label][1]
    versions = read(ROOT / migration.REGISTRY)["releases"]
    idx, = (i for i, v in enumerate(versions) if v.get("source_commit") == baseline["source_commit"])
    runtime = versions[idx]
    assert store.digest(runtime["runtime_sources"]) == baseline["runtime_digest"]
    assert runtime["archive_sha256"] == sha((HERE / "source-history.tar.gz").read_bytes())
    data = migration_fixtures.archive(idx)
    prior = {k: data["pr534/source/" + k] for k in engine.RUNTIME_FILES}
    assert {k: sha(v) for k, v in prior.items()} == runtime["runtime_sources"]
    assert {k for k, v in prior.items() if (ROOT / k).read_bytes() != v} == {migration.REGISTRY, protocol.REGISTRY}
    old = json.loads(prior[protocol.REGISTRY])["releases"]
    assert read(ROOT / protocol.REGISTRY)["releases"][:-2] == old
    assert read(ROOT / migration.REGISTRY)["releases"][:-1] == json.loads(prior[migration.REGISTRY])["releases"]
    assert baseline["before"] == dict(rev780="protocol_unsupported", discovery="protocol_unsupported")
    assert not any(r["to_protocol_sha256"] == webm["candidate_protocol"] for r in old)
    assert old[-1]["archive_sha256"] == baseline["previous_review"]
    host = read(HERE / "contracts.json")
    assert host["source_sha256"] == baseline["runtime_digest"] and len(host["tests"]) == 2
    for result in host["tests"].values():
        assert "Ran 9 tests" in result and result.count(" ... ok") == 9 and result.endswith("OK\n")
    upgrade = host["upgrade"]
    assert upgrade["verified_snapshot"] and upgrade["repeated_tool_reads"] == 0
    assert upgrade["altered_source"] == "runtime_unsupported"
    assert {row["before"] for row in upgrade["tasks"].values()} == {
        "REQUEST_UNKNOWN", "TOOL_UNKNOWN", "COMPLETED", "TOOLS_PENDING"}
    assert all(row["before"] == row["after"] for row in upgrade["tasks"].values())
    return expected, old[-1]["template_sha256"]


def verify_device(expected):
    current = read(HERE / "device.json")
    initial = read(HERE / "first.json.gz")
    assert initial["lease"]["status"] == "COMMAND_FAILED" and initial["device"]["status"] == "INCOMPLETE"
    assert not initial["tasks"] and not initial["exchanges"] and "use build or .q4t-work" in initial["error"]
    assert initial["device"]["servers"]["rev780"]["servers"][0]["exit"] == 0
    assert initial["device"]["before"] == current["before"]
    for item in (current, initial["device"]):
        assert item["ports_free"] and item["protected_unchanged"] and len(item["before"]) == 13
    assert current["status"] == "PASS" and current["writer_profiles"] == ["discovery", "rev780"]
    assert current["publication"] == 780 and current["servers"].keys() == expected.keys()
    for label, record in current["servers"].items():
        item, = record["servers"]
        assert (item["binary"], item["protocol"]) == expected[label]
        assert item["ready_after_tasks"] and item["exit"] == item["aliases"] == 0
    samples = [json.loads(row) for row in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(read(HERE / "lease.json"), samples)
    assert len({pid for row in samples for pid in row["pids"]}) == 3 and not samples[-1]["pids"]
    for time in (initial["timing"], read(HERE / "timing.json")):
        assert time["start"]["event"] == "lease_acquired" and time["end"]["event"] == "lease_released"
        assert time["seconds"] == round(time["end"]["monotonic"] - time["start"]["monotonic"], 2)


def verify_history(label, task, source, target, template):
    stored = read(HERE / "tasks.json")[label]
    first, second = task["exchanges"]
    final = task["final"]
    assert final["state"] == "COMPLETED" and final["outcome"] == "ANSWERED"
    assert final["runs"] == final["preflight_checks"] == final["requests"] == 2
    assert final["tool_attempts"] == final["saved_tool_results"] == final["migrations"] == 1
    assert final["read_repetitions"] == final["remaining_requests"] == final["remaining_tools"] == 0
    before = task["before"]
    assert before["writer_exit"] == -9 and before["prefix"] == stored["saved_revision"]
    assert task["repeated_apply_unchanged"] and protocol.checksum(task["plan"])
    events = stored["event_sequence"]
    assert events.count("tool_started") == events.count("tool_result") == events.count("migration") == 1
    assert events.index("tool_result") < events.index("migration") < events.index("run", 1) < len(events) - 1
    assert events[-1] == "final" and stored["reader_source"] == store.digest(engine.sources())
    assert stored["served_model"] == MODEL and stored["previous_state"] == "TOOLS_PENDING"
    assert all(count == 1 for count in stored["original_counters"].values())
    versions = read(ROOT / migration.REGISTRY)["releases"]
    original, = (row for row in versions if row["release"] == stored["source_release"])
    assert task["runtime"] == original["release"] and before["source"] == store.digest(original["runtime_sources"])
    assert task["runtime"].startswith("rev780-source-" if label == "rev780" else "pr533-main-")
    bindings = [dict(model=MODEL, template_sha256=template, protocol_sha256=d) for d in (source, target)]
    review = protocol.reviewed(*bindings)
    assert review == task["review"] and review["archive_sha256"] == sha((HERE / "records.tar.gz").read_bytes())
    try:
        protocol.reviewed(*reversed(bindings))
    except store.ContractError as error:
        assert error.code == "protocol_unsupported"
    else:
        raise AssertionError("unreviewed reverse protocol")
    observation = (HERE / (label + "-read.jsonl")).read_bytes()
    assert sha(observation) == before["reads"] and len(observation.splitlines()) == 1
    observed = json.loads(observation)
    assert observed["result"]["source"]["sha256"] == sha((ROOT / "docs/MODEL.md").read_bytes())
    for i, row in enumerate((first, second)):
        request, plan = row["request"], json.loads(row["plan"])
        assert request["tools"] == engine.TOOLS and request["max_tokens"] == 256
        assert request["tool_choice"] == ("required", "none")[i]
        assert request["messages"][1] == dict(role="user", content=QUESTION)
        budget.validate(plan, request, bindings[i], served_model=MODEL)
        reply = engine.chat.read_sse(io.BytesIO(row["stream"].encode()))
        assert reply.model == request["model"] == MODEL and reply.id == request["request_id"]
        assert reply.usage["prompt_tokens"] == plan["prompt_tokens"]
        if i == 0:
            invocation, = engine.chat.prepare_tool_calls(reply, engine.VALIDATORS)
            assert invocation.name == "read_project_record"
            assert invocation.arguments == dict(path="docs/MODEL.md", start_line=1, line_count=24)
            msg = second["request"]["messages"][-1]
            assert invocation.call_id == observed["invocation"]["call_id"] == msg["tool_call_id"]
            assert json.loads(msg["content"])["source"] == observed["result"]["source"]
        else:
            assert reply.finish_reason == "stop" and reply.message["content"] == final["answer"]
            assert "Qwen4ExpForConditionalGeneration" in final["answer"] and "[docs/MODEL.md:L1-L24]" in final["answer"]


if __name__ == "__main__":
    expected, template = verify_sources()
    verify_device(expected)
    wire = read(HERE / "wire.json.gz")
    assert set(wire) == {"rev780", "discovery"}
    for label, task in wire.items():
        verify_history(label, task, expected[label][1], expected["candidate"][1], template)
    print("Verified both directed upgrades, four source states, 18 migration checks and two interrupted project reads.")
