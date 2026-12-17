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

ISSUED = HERE.parent / "serve-storage-guard-release-20261216"
MODEL = "qwen3.8-flash-next"


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def sha(data):
    return sha256(data).hexdigest()


def verify_sources():
    baseline = read(HERE / "baseline.json")
    previous = HERE.parent / "serve-storage-task-continuity-20261216/records.tar.gz"
    assert sha(previous.read_bytes()) == baseline["previous_review"]
    current = HERE.parent / "serve-combined-delivery-20261217"
    programs = read(current / "programs.json")
    installed = read(ISSUED / "registration/packages.json")
    assert len(baseline["cases"]) == 6 and set(baseline["before"]) == set(baseline["cases"])
    assert set(baseline["before"].values()) == {"protocol_unsupported"}
    maps = {}
    with tarfile.open(previous) as old, tarfile.open(HERE / "records.tar.gz") as archive:
        for label, pkg in baseline["packages"].items():
            raw = archive.extractfile(label + ".json").read()
            files = maps[label] = json.loads(raw)
            assert len(files) == (1152 if label.startswith("old-") else 1156) and sha(raw) == pkg["inventory"]
            assert sha("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode()) == pkg["protocol"]
            if label.startswith("old-"):
                original = installed[pkg["role"]]
                assert pkg["manifest"] == original["manifest_sha256"] and pkg["engine"] == original["binary"]
                assert pkg["protocol"] == original["protocol"] and pkg["ingress"] == original["ingress_sha256"]
            else:
                new = programs[pkg["role"]]
                sealed = read(current / "packages.json")[pkg["role"]]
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
    assert len(delta) == 62 and delta == changes("old-reserve", "reserve") and grading <= delta
    assert {name: maps["main"][name] for name in delta} == read(current / "preview.json")["changes"]
    assert delta | {"src/service/ingress_main.cpp"} == set(read(current / "freeze.json")["native"])
    updated = read(current / "preview.json")["updated_fallback_inputs"]
    assert set(updated) == grading
    for name in delta:
        assert maps["main"][name] == sha((ROOT / name).read_bytes())
        if name in grading:
            assert maps["reserve"][name] == updated[name]["after"]["sha256"]
            assert maps["old-reserve"][name] == updated[name]["before"]["sha256"]
        else:
            assert maps["reserve"][name] == maps["main"][name]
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
            assert sha(history.extractfile("pr794/source/" + name).read()) == pin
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
    assert previous == read(current / "transitions.json")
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
    assert "Ran 47 tests" in log and log.endswith("OK\n")
    return baseline, grants[0]["template_sha256"]


def verify_device(baseline):
    current = read(HERE / "device.json")
    assert current["ports_free"] and current["protected_unchanged"] and len(current["before"]) == 13
    assert current["status"] == "PASS" and current["writer_profiles"] == sorted(baseline["cases"])
    assert current["publication"] == 792 and current["starts_limit"] == 5 and current["chat_limit"] == 12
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
        assert task["runtime"].startswith("pr794-main-")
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



def verify_extensions():
    import runpy
    audit = read(HERE / 'success-audit.json.gz')
    checker = runpy.run_path(str(HERE / 'success_contract.py'))
    bundle = ROOT / 'docs/serve-openapi-bundle-v1.json'
    assert sha(bundle.read_bytes()) == audit['openapi']
    issued = read(ISSUED / 'issued.json')
    assert audit['reference'] == issued['method_reference']
    schema = read(bundle)
    definitions = schema['components']['schemas']['serve-application-v1.schema.json']['$defs']
    creates = checker['CREATES']
    ops = {p: schema['paths']['/v1'+p]['post'] for p in creates}
    selected = set(creates.values()) | {definitions[k]['$ref'].split('/')[-1] for k in creates.values()}
    defs = {key: definitions[key] for key in selected}
    from tools.serve_audit import scope_routes
    assert sha(scope_routes.SCOPE.read_bytes()) == audit['reference']['scope']
    routes = {r['path']: r for r in scope_routes.compare(read(scope_routes.SCOPE), schema)}
    for row in audit['rows']:
        match = routes[row['path']]
        assert row['declared'] == (row['method'] in match['issued_methods'])
        if row['declared']:
            actual = schema['paths'][match['issued_path']][row['method'].lower()]['responses']
            assert sorted(k for k in actual if k.startswith('2') or k == '101') == row['issued_success']
    release = HERE.parent / 'serve-combined-delivery-20261217'
    for role, pkg in read(release / 'packages.json').items():
        assert pkg['openapi_sha256'] == audit['openapi']
        replay = read(release / ('cross-'+role+'.json'))['evals']
        args = (audit['rows'], ops, defs, replay)
        assert checker['check'](*args) == audit['extra']
        assert checker['negatives'](*args) == audit['rejected'] == 14


def verify_packaged():
    import runpy
    actor = HERE.parent / "serve-program-choice-20261216/business.py"
    data = read(HERE / "packaged.json.gz")
    code = read(HERE / "sealed-driver.json.gz")
    plan, rows, wires = (data[k] for k in ("plan", "executions", "wire"))
    assert sha(actor.read_bytes()) == plan["caller"]
    assert sha(code["sealed.py"].encode()) == plan["driver_sha256"]
    assert sha(code["sealed-exercise.py"].encode()) == plan["actor_sha256"]
    assert sha((ISSUED / "issued.json").read_bytes()) == plan["issued_sha256"]
    assert len(plan["protected"]) == 20
    assert plan["protected"]["build/q4t"] == read(ISSUED / "registration/packages.json")["primary"]["binary"]
    assert plan["packages"] == read(HERE.parent / "serve-combined-delivery-20261217/packages.json")
    assert len(rows) == len(wires) == plan["maximum_starts"] == 3
    assert sum(row["http_calls"] for row in rows) == 38 <= plan["maximum_public_requests"]
    assert sum(row["model_requests"] for row in rows) == 6 == plan["maximum_generations"]
    lease, samples = data["lease"], data["samples"]
    verify_lease_samples(lease, samples)
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert {p for sample in samples for p in sample["pids"]} == {r["pid"] for r in rows}
    assert len({r["pid"] for r in rows}) == 3 and not samples[-1]["pids"]
    start, end = data["timing"]
    assert start["event"] == "lease_acquired" and end["event"] == "lease_released"
    assert 0 < end["monotonic"] - start["monotonic"] < 900
    forced = runpy.run_path(str(actor))
    value = forced["record"]()
    assert value == {"revision": 792} and plan["registered"] == 792

    def body(entry):
        return json.loads(entry["body"])

    def lookup(request, receipt):
        assert request["path"] == receipt["path"]
        assert request["key"] and request["key"] == receipt["key"]
        assert receipt["request"] == dict(request["request"], q4t_replay_only=True)
        return body(receipt)

    original = wires[0]
    for key in ("batch", "create"):
        assert not original[key]["consumed"] and not original[key]["body"]
    batch = body(original["batch-done"])
    assert original["batch-done"]["retry"] and original["batch-done"]["request"] == original["batch"]["request"]
    assert batch["id"] == lookup(original["batch"], original["batch-recovered"])["id"]
    assert batch == body(original["poll-0"]) and batch["status"] == "completed"
    assert batch["request_counts"] == dict(total=1, completed=1, failed=0)
    assert batch["input_file_id"] == body(original["upload"])["id"]
    assert original["output"]["path"] == "/service/v1/files/" + batch["output_file_id"] + "/content"
    assert body(original["output"])["custom_id"] == "check-42"
    chat = body(original["chat"])
    for result in (chat, body(original["output"])["response"]["body"]):
        assert result["choices"][0]["message"]["content"].strip() == "42"
    convo = lookup(original["create"], original["conversation"])
    definition = body(original["eval"])
    ids = [obj["id"] for obj in (chat, batch, definition, convo)]
    assert len(set(ids)) == 4
    for i, role in enumerate(("primary", "fallback", "primary")):
        row, wire, pkg = rows[i], wires[i], plan["packages"][role]
        assert row["wire_sha256"] == sha(gzip.compress(json.dumps(wire, ensure_ascii=False).encode(), mtime=0))
        assert row["role"] == role and row["status"] == "PASS" and row["starts"] == 1
        assert row["manifest"] == pkg["manifest_sha256"] and row["engine"] == pkg["binary"]
        assert row["protocol"] == pkg["protocol"] and row["ingress"] == pkg["ingress_sha256"]
        assert row["registered_unchanged"] and row["ports_free"] and row["model_exit"] == 0
        quota = row["quota"]
        assert quota["enabled"] and not quota["poisoned"] and quota["event"] == "server_destroyed"
        assert not any(quota[k] for k in ("charged_bytes", "pending_bytes", "unknown_bytes", "live_bytes", "entries"))
        business = row["business"]
        assert row["http_calls"] == len(wire) + 1 == business["requests"] + 1
        assert row["model_requests"] == business["generations"] == 3 - i
        assert business["ids"] == ids and business["metrics"]["opened"] == [0, 0]
        assert all(x > 0 for x in business["metrics"]["closed"])
        assert wire["missing-prefix"]["path"] == "/v1/batches"
        for label, exchange in wire.items():
            reject = label.startswith("reject-program-")
            status = {"eval": 201, "foreign": 404, "missing-prefix": 400}.get(label, 409 if reject else 200)
            assert exchange["status"] == status
            assert exchange["tenant"] == ("beta" if reject or label == "foreign" else "alpha")
            assert label == "missing-prefix" or exchange["path"].startswith("/service/v1/")
        if i != 2:
            assert wire["dispatch"]["key"] == "program-" + role
            assert business["started"] == body(wire["dispatch"])["id"]
        if i == 0:
            continue
        assert business["metrics"]["after-reads"] == [0, 0]
        recovered = lookup(original["chat"], wire["read-chat"])
        assert recovered["id"] == chat["id"] and recovered["choices"] == chat["choices"]
        assert lookup(original["batch"], wire["read-batch"]) == batch
        assert body(wire["list"])["data"] == [batch]
        assert lookup(original["create"], wire["read-conversation"]) == convo
        assert lookup(original["eval"], wire["read-eval"]) == definition
        previous = rows[i-1]["role"]
        dispatch = wires[i-1]["dispatch"]
        restored = lookup(dispatch, wire["recover-program-" + previous])
        assert restored["id"] == business["resumed"] == body(dispatch)["id"]
        assert restored["output"] == body(dispatch)["output"]
        denied = wire["reject-program-" + previous]
        assert lookup(dispatch, denied)["error"]["code"] == "stored_write_outcome_unknown"
        assert denied["retry_header"] == "false"
        combined = dict(dispatch=dispatch, answer=wire["answer"], saved=wire["saved"], foreign=wire["foreign"])
        observed = forced["check"](combined, value)
        assert observed == business["continuation"] and observed["answer"] == value
        assert observed["direct_calls"] == 0 and observed["children"] == 1


if __name__ == "__main__":
    verify_extensions()
    verify_packaged()
    baseline, template = verify_sources()
    verify_device(baseline)
    wire = read(HERE / "wire.json.gz")
    assert set(wire) == set(baseline["cases"]) == set(read(HERE / "tasks.json"))
    assert len({row["final"]["task_id"] for row in wire.values()}) == 6
    for label, task in wire.items():
        source, target = [baseline["packages"][v]["protocol"] for v in baseline["cases"][label]]
        verify_history(label, task, source, target, template)
    print("Verified six migration grants, 54 migration cases, six interrupted reads and twelve TLS Chat exchanges.")
