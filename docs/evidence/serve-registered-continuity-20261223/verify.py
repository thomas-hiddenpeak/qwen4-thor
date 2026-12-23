"""Offline verification of directed release transitions, SQLite continuity and exact task outcomes."""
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

ISSUED = HERE.parent / "serve-combined-delivery-20261217"
MODEL = "qwen3.8-flash-next"


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def sha(data):
    return sha256(data).hexdigest()


def verify_packages(current, installed, programs, baseline):
    dist = read(HERE / "distribution-plan.json")
    packages = read(HERE / "packages.json")
    assert dist["format"] == "q4t-incremental-distribution-v4"
    assert dist["publication_revision"] == 794 and dist["require_live_workers"]
    assert dist["source_commit"] == baseline["source_commit"]
    assert set(dist["roles"]) == set(packages) == {"primary", "fallback"}
    for role, pkg in packages.items():
        report = read(HERE / f"distribution-{role}.json")
        summary = report["distribution"]
        manifest = report["manifest"]
        old = installed[role]["manifest_sha256"]
        frozen = dist["roles"][role]
        assert summary["role"] == pkg["role"] == role
        assert manifest == pkg["manifest_sha256"]
        assert pkg["parent"] == summary["predecessor"] == frozen["manifest"] == old
        assert summary["plan_sha256"] == sha((HERE / "distribution-plan.json").read_bytes())
        assert summary["source_commit"] == dist["source_commit"] == pkg["manager"]
        assert summary["client_commit"] == dist["client_commit"] == pkg["client_source"]
        workers = dist["live_workers"]
        assert summary["live_workers"] == {"engine": pkg["binary"], "files": workers["files"],
                                           "record_sha256": workers["sha256"]}
        assert sha((ROOT / workers["record"]).read_bytes()) == workers["sha256"]
        assert summary["members"] == len(frozen["files"]) == 208
        assert len(frozen["changes"]) == 24 and len(frozen["previous_clients"]) == 13
        assert len(report["schemas"]) == 11 and report["profile"] == "q4t-release-declarations-v3"
        assert programs[role]["engine"] == pkg["binary"] and programs[role]["protocol"] == pkg["protocol"]
        assert programs[role]["source"] == pkg["native_source"]
        clients = read(HERE / f"cli-{role}.json")
        assert clients == pkg["client_files"] and len(clients) == pkg["reader_count"] == 18
        assert {"engine/clients/" + name: pin for name, pin in clients.items()} == {
            k: v for k, v in frozen["files"].items() if k.startswith("engine/clients/")}
        permit = read(HERE / f"migration-{role}.json")
        peer = "fallback" if role == "primary" else "primary"
        reference = current / f"{role}-registry.json"
        review = read(reference)
        assert permit["preseal_matches"] and permit["preseal"] == sha(reference.read_bytes())
        assert permit["role"] == role and permit["previous"] == review["parent"] == old
        assert permit["target"] == manifest and permit["peer"] == packages[peer]["manifest_sha256"]
        assert permit["manager"] == frozen["files"]["source/tools/serve_recovery/profile_migration.py"]
        assert permit["permit_format"] == "q4t-profile-migration-permit-v7" and permit["malformed_refused"]
        expected = {"explicit_upgrade": permit["permit_sha256"],
                    "explicit_peer": permit["verified"]["explicit_peer_sha256"],
                    "automatic_peer": permit["automatic_peer_sha256"]}
        assert expected == {k: v["sha256"] for k, v in review["accepted"].items()}
        for name in ("automatic_upgrade", "explicit_downgrade", "automatic_downgrade"):
            assert permit["verified"][name] == dict(refused=True, error=review["rejected"][name])
    assert packages["primary"]["client_files"] == packages["fallback"]["client_files"]


def verify_accounting(baseline, wire):
    rows = read(HERE / "accounting.json")
    servers = read(HERE / "device.json")["servers"]
    assert rows.keys() == servers.keys()
    actual = {}
    for step, row in rows.items():
        quota = row["quota"]
        assert quota["enabled"] and 0 < quota["peak_bytes"] <= quota["limit_bytes"]
        assert not any(quota[name] for name in ("poisoned", "charged_bytes", "live_bytes", "pending_bytes",
                                                "unknown_bytes", "entries", "contract_failures", "backend_failures",
                                                "byte_rejections", "entry_rejections", "stream_rejections"))
        for line in row["ends"]:
            assert " event=end " in line and " released=1 outcome=success reason=completed " in line
            rid = line.split(" id=")[1].split()[0]
            assert rid not in actual
            actual[rid] = servers[step]["role"]
    assert len(actual) == 12
    assert actual == {row["request"]["request_id"]: role for name, task in wire.items()
                      for row, role in zip(task["exchanges"], baseline["cases"][name], strict=True)}


def verify_sources():
    baseline = read(HERE / "baseline.json")
    previous = HERE.parent / "serve-combined-continuity-20261217/records.tar.gz"
    assert sha(previous.read_bytes()) == baseline["previous_review"]
    current = HERE.parent / "serve-native-continuity-20261223"
    programs = read(current / "programs.json")
    installed = read(ISSUED / "registration/packages.json")
    assert len(baseline["cases"]) == 6 and set(baseline["before"]) == set(baseline["cases"])
    assert set(baseline["before"].values()) == {"protocol_unsupported"}
    maps = {}
    with tarfile.open(previous) as old, tarfile.open(HERE / "records.tar.gz") as archive:
        for label, pkg in baseline["packages"].items():
            raw = archive.extractfile(label + ".json").read()
            files = maps[label] = json.loads(raw)
            assert len(files) == (1156 if label.startswith("old-") else 1159) and sha(raw) == pkg["inventory"]
            assert sha("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode()) == pkg["protocol"]
            if label.startswith("old-"):
                original = installed[pkg["role"]]
                assert pkg["manifest"] == original["manifest_sha256"] and pkg["engine"] == original["binary"]
                assert pkg["protocol"] == original["protocol"] and pkg["ingress"] == original["ingress_sha256"]
            else:
                new = programs[pkg["role"]]
                sealed = read(HERE / "packages.json")[pkg["role"]]
                assert pkg["manifest"] == sealed["manifest_sha256"] and pkg["ingress"] == sealed["ingress_sha256"]
                assert pkg["engine"] == new["engine"] and pkg["ingress"] == new["ingress"]
                assert pkg["protocol"] == new["protocol"] and pkg["inventory"] == new["source_inventory"]
        for key, name in (("old-main", "main"), ("old-reserve", "reserve")):
            assert maps[key] == json.load(old.extractfile(name + ".json"))
        diff = archive.extractfile("roles.diff").read().decode()
    def changes(first, second):
        assert maps[first].keys() <= maps[second].keys()
        return {name for name in maps[second] if maps[first].get(name) != maps[second][name]}
    grading = {"src/server/" + name for name in ("eval_model_grading.cpp", "eval_model_grading.h", "eval_runs.cpp")}
    assert grading == changes("main", "reserve") == changes("old-main", "old-reserve")
    assert grading == {line[12:] for line in diff.splitlines() if line.startswith("+++ reserve/")}
    delta = changes("old-main", "main")
    assert len(delta) == 130 and delta == changes("old-reserve", "reserve") and not grading & delta
    plan = read(current / "native-plan.json")
    assert {name: maps["main"][name] for name in delta} == plan["preview"]["changes"]
    assert delta | {"src/service/ingress_main.cpp", "src/service/ingress_transport.cpp"} == {
        k for k in plan["changes"] if k.startswith(("src/", "include/"))}
    assert plan["preview"]["retained_fallback_inputs"] == {n: maps["reserve"][n] for n in grading}
    for name in delta:
        assert maps["main"][name] == maps["reserve"][name] == sha((ROOT / name).read_bytes())
    verify_packages(current, installed, programs, baseline)
    report = read(HERE / "contracts.json")
    assert report["registered_edges"] == len(report["tests"]) == 6
    assert report["unregistered_reverse_denied"] and report["ambiguous_rejected"]
    for text in report["tests"].values():
        assert text.count(" ... ok") == 9 and "Ran 9 tests" in text and text.endswith("OK\n")
    previous_tasks = report["upgrade"]
    assert previous_tasks["verified_snapshot"] and previous_tasks["repeated_tool_reads"] == 0
    assert previous_tasks["altered_source"] == "runtime_unsupported"
    assert {row["before"] for row in previous_tasks["tasks"].values()} == {
        "REQUEST_UNKNOWN", "TOOL_UNKNOWN", "COMPLETED", "TOOLS_PENDING"}
    assert all(row["before"] == row["after"] for row in previous_tasks["tasks"].values())
    versions = read(ROOT / migration.REGISTRY)["releases"]
    writer, = [row for row in versions if row.get("source_commit") == baseline["source_commit"]]
    assert writer["archive_sha256"] == sha((HERE / "source-history.tar.gz").read_bytes())
    assert store.digest(writer["runtime_sources"]) == report["source_sha256"] == baseline["runtime_digest"]
    assert {name for name, pin in engine.sources().items() if writer["runtime_sources"][name] != pin} == {
        protocol.REGISTRY, migration.REGISTRY}
    with tarfile.open(HERE / "source-history.tar.gz") as history:
        for name, pin in writer["runtime_sources"].items():
            assert sha(history.extractfile("pr1466/source/" + name).read()) == pin
    grants = [v for v in read(ROOT / protocol.REGISTRY)["releases"]
              if v["evidence"] == str((HERE / "records.tar.gz").relative_to(ROOT))]
    assert len(grants) == 6 and {v["release"] for v in grants} == set(report["tests"])
    assert len({g["template_sha256"] for g in grants}) == 1
    cycles = read(HERE / "roundtrip.json")
    states = {"request": "REQUEST_UNKNOWN", "tool_started": "TOOL_UNKNOWN", "tool_result": "COMPLETED"}
    assert len(cycles) == 6 and {(row["origin"], row["boundary"]) for row in cycles} == {
        (name, cut) for name in ("main", "reserve") for cut in states}
    for row in cycles:
        assert row["refused_extra"] == "task_budget" and len(row["grants"]) == 8
        assert row["final"] == states[row["boundary"]]
        assert row["reads"] == row["new_generations"] == int(row["boundary"] == "tool_result")
        role = row["origin"]
        for name in row["grants"]:
            grant, = [g for g in grants if g["release"] == name]
            assert grant["from_protocol_sha256"] == baseline["packages"][role]["protocol"]
            role = "reserve" if role == "main" else "main"
            assert grant["to_protocol_sha256"] == baseline["packages"][role]["protocol"]
        assert role == row["origin"]
    previous = read(HERE / "preflight-before.json")
    report = read(HERE / "preflight.json")
    assert previous["transitions"] == plan["preview"]["transitions"]
    assert previous["registry_sha256"] == plan["preview"]["registry_sha256"]
    assert previous["preview_sha256"] == sha((HERE / "preview.json").read_bytes())
    assert read(HERE / "preview.json") == plan["preview"]
    assert previous["preview_sha256"] == report["preview_sha256"]
    assert previous["needs_review"] == 6 and report["needs_review"] == 0
    assert previous["registry_sha256"] == writer["runtime_sources"][protocol.REGISTRY]
    assert report["registry_sha256"] == engine.sources()[protocol.REGISTRY]
    assert previous["manifests"] == report["manifests"] and previous["bindings"] == report["bindings"]
    keys = {}
    for label, pkg in baseline["packages"].items():
        group = "previous" if label.startswith("old-") else "candidate"
        role = pkg["role"]
        assert report["manifests"][group][role] == pkg["manifest"]
        assert report["bindings"][group][role] == dict(model=MODEL, template_sha256=grants[0]["template_sha256"],
                                                        protocol_sha256=pkg["protocol"])
        keys[label] = group + "/" + role
    missing = {(keys[a], keys[b]) for a, b in baseline["cases"].values()}
    assert {(r["source"], r["target"]) for r in previous["transitions"] if r["status"] == "needs_review"} == missing
    assert len(report["transitions"]) == 6 and all(row["status"] == "reviewed" for row in report["transitions"])
    assert {(r["source"], r["target"]) for r in report["transitions"]} == missing
    for row in report["transitions"]:
        assert sha((ROOT / row["evidence"]).read_bytes()) == row["archive_sha256"]
    log = (HERE / "preflight-tests.log").read_text()
    assert "Ran 52 tests" in log and log.endswith("OK\n")
    return baseline, grants[0]["template_sha256"]


def verify_device(baseline):
    current = read(HERE / "device.json")
    assert current["ports_free"] and current["protected_unchanged"] and len(current["before"]) == 13
    assert current["status"] == "PASS" and current["writer_profiles"] == sorted(baseline["cases"])
    assert current["publication"] == 794 and current["starts_limit"] == 5 and current["chat_limit"] == 12
    assert len(current["servers"]) == 5
    assert current["ingress"] == {k: p["ingress"] for k, p in baseline["packages"].items()}
    assert current["ingress"]["old-main"] == current["ingress"]["old-reserve"]
    assert current["ingress"]["main"] == current["ingress"]["reserve"] != current["ingress"]["old-main"]
    for i, name in enumerate(("old-main", "old-reserve", "reserve", "main", "reserve")):
        record = current["servers"]["step-" + str(i)]
        assert record["role"] == name and record["ingress"] == current["ingress"][name]
        item, = record["servers"]
        expected = baseline["packages"][name]
        assert item["binary"] == expected["engine"] and item["protocol"] == expected["protocol"]
        assert item["ready_after_tasks"] and item["exit"] == item["aliases"] == 0
    samples = [json.loads(row) for row in gzip.decompress((HERE / "nvml.jsonl.gz").read_bytes()).splitlines()]
    lease = read(HERE / "lease.json")
    verify_lease_samples(lease, samples)
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert len({pid for row in samples for pid in row["pids"]}) == 5 and not samples[-1]["pids"]
    time = read(HERE / "timing.json")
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
    assert task["runtime"] == stored["source_release"]
    if label.startswith("old-"):
        original, = (row for row in versions if row["release"] == task["runtime"])
        assert task["runtime"].startswith("pr1466-main-")
        assert before["source"] == store.digest(original["runtime_sources"])
    else:
        assert task["runtime"] == "current" and before["source"] == stored["reader_source"]
    bindings = [dict(model=MODEL, template_sha256=template, protocol_sha256=d) for d in (source, target)]
    review = protocol.reviewed(*bindings)
    assert review == task["review"] and review["archive_sha256"] == sha((HERE / "records.tar.gz").read_bytes())
    if label.startswith("old-"):
        try:
            protocol.reviewed(*reversed(bindings))
        except store.ContractError as error:
            assert error.code == "protocol_unsupported"
        else:
            raise AssertionError("unreviewed downgrade")
    else:
        reverse = protocol.reviewed(*reversed(bindings))
        assert reverse["release"] != review["release"]
        assert reverse["archive_sha256"] == review["archive_sha256"]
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
    baseline, template = verify_sources()
    verify_device(baseline)
    wire = read(HERE / "wire.json.gz")
    verify_accounting(baseline, wire)
    assert set(wire) == set(baseline["cases"]) == set(read(HERE / "tasks.json"))
    assert len({row["final"]["task_id"] for row in wire.values()}) == 6
    for label, task in wire.items():
        source, target = [baseline["packages"][v]["protocol"] for v in baseline["cases"][label]]
        verify_history(label, task, source, target, template)
    print("Verified both sealed distributions, six migration grants, 54 migration cases, six interrupted reads and twelve TLS Chat exchanges.")
