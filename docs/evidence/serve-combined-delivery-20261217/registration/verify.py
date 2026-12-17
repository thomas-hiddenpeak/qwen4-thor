"""Reconstruct the two sealed requests and verify the stopped publication."""
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
ROOT = PHASE.parents[2]
sys.path[:0] = [str(HERE), str(PHASE), str(ROOT)]
sys.path.insert(0, str(HERE.parents[1] / "serve-reader-provider-release-20261215"))
from capacity_actor import check_http, READER
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def managed():
    result = read(HERE / "managed.json")
    lease = read(HERE / "managed-lease.json")
    roles = read(HERE / "packages.json")
    migrations = read(HERE / "migrations.json")
    plan = read(HERE / "distribution-plan.json")
    reuse = read(HERE / "source-reuse.json")
    frozen = read(PHASE / "distribution-plan.json")
    assert result["status"] == "PASS" and result["physical_revision"] == 792
    assert result["model_starts"] == len(roles) == 2 and result["model_requests"] == 4 and result["http_requests"] == 8
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["lease_inherited_by_child"] and lease["nvml_session"]["worker_reaped"]
    pids = set()
    with tarfile.open(HERE / "managed.http.tar.gz") as archive:
        def raw(name):
            return archive.extractfile(name).read()
        def item(name):
            return json.loads(raw(name))
        samples = [json.loads(line) for line in raw("nvml-queries.jsonl").splitlines()]
        verify_lease_samples(lease, samples)
        for run in result["packages"]:
            role = run["role"]
            pkg = roles[role]
            receipt = read(HERE / ("distribution-" + role + ".json"))
            assert receipt["manifest"] == pkg["manifest_sha256"] == run["package"]
            assert receipt["distribution"]["members"] == 203 and receipt["distribution"]["role"] == role
            assert receipt["distribution"]["plan_sha256"] == sha((HERE / "distribution-plan.json").read_bytes())
            assert receipt["distribution"]["source_commit"] == pkg["manager"] == plan["source_commit"]
            assert receipt["distribution"]["client_commit"] == pkg["client_source"] == plan["client_commit"]
            members = plan["roles"][role]
            assert set(members["changes"]) == set(frozen["roles"][role]["changes"]) | {
                "source/tools/serve_recovery/profile_live_reuse.py"}
            assert len(members["changes"]) == 13 and len(members["files"]) == 203
            assert migrations[role]["previous"] == pkg["parent"] and migrations[role]["target"] == run["package"]
            assert migrations[role]["malformed_refused"] and migrations[role]["model_starts"] == 0
            prefix = role + "/"
            observed = item(prefix + "observed.json")
            cleanup = item(prefix + "cleanup.json")
            assert observed == run["observed"] and observed["business_ready"] and observed["model_generation"] == 1
            assert observed["engine_sha256"] == run["binary"] == pkg["binary"]
            assert cleanup["models"] == [[observed["model_pid"], observed["model_start_ticks"]]]
            assert all(cleanup[k] for k in ("normal_stop", "ports_free", "owned_processes_gone"))
            assert run["cleanup_sha256"] == sha(raw(prefix + "cleanup.json"))
            pids.add(observed["model_pid"])
            metrics = item(prefix + "client/result.json")
            sdk = item(prefix + "client/sdk.json")
            wire = json.loads(gzip.decompress(raw(prefix + "client/http.json.gz")))
            check_http(wire, sdk)
            assert sdk["transport"] == "http" and sdk["reader_sha256"] == pkg["client_files"][READER]
            assert sdk["stream_reader_sha256"] == pkg["client_files"]["tools/serve_responses/stream_client.py"]
            assert migrations[role]["manager"] == members["files"]["source/tools/serve_recovery/profile_migration.py"]
            permit = migrations[role]
            assert len(permit["automatic_peer_sha256"]) == len(permit["permit_sha256"]) == 64
            peer = "fallback" if role == "primary" else "primary"
            assert permit["peer"] == roles[peer]["manifest_sha256"]
            assert permit["permit_format"] == "q4t-profile-migration-permit-v7"
            refusals = {"explicit_downgrade", "automatic_upgrade", "automatic_downgrade"}
            assert set(permit["verified"]) == refusals | {"explicit_peer_sha256"}
            assert len(permit["verified"]["explicit_peer_sha256"]) == 64
            for key in refusals:
                refusal = permit["verified"][key]
                assert refusal["refused"] is True and "cannot lose or add features" in refusal["error"]
            assert sdk["official_python"] == ("2.8.1" if role == "primary" else "2.33.0")
            assert run["metrics"] == metrics and metrics["official_python"] == sdk["official_python"]
            assert run["client_sha256"] == sha(raw(prefix + "client/result.json"))
            assert metrics["sdk_capture_sha256"] == sha(raw(prefix + "client/sdk.json"))
            assert metrics["wire_sha256"] == sha(raw(prefix + "client/http.json.gz"))
            assert metrics["model_requests"] == sdk["model_requests"] == 2
            assert metrics["http_requests"] == sdk["requests"] == 4
            assert sdk["reason"] == metrics["reason"] == "completed"
            assert sdk["stored_matches"] and sdk["foreign_status"] == 404
            assert metrics["answer_matched"] and metrics["answer"] == sdk["answer"]
            assert metrics["citation"] == sdk["citation"] == "[docs/MODEL.md:L1-L3]"
            assert all(pkg["client_files"][n] == h for n,h in reuse["client_sources"].items())
        assert len(pids) == 2 and {p for sample in samples for p in sample["pids"]} == pids
        assert not samples[-1]["pids"] and len(samples) == result["strict_samples"]
    pins = read(PHASE / "change-validation.json")["inputs"]
    assert len(reuse["client_sources"]) == 9 and len(reuse["service_sources"]) == 4
    assert len(reuse["source_receipts"]) == 93
    assert reuse["changed_schema_files"] == ["schemas/application.json", "schemas/completion_request.json", "schemas/message.json", "schemas/openapi.json"]
    for group in ("client_sources", "service_sources", "source_receipts"):
        for path, pin in reuse[group].items():
            if group == "client_sources":
                # Distribution uses the reviewed client snapshot, independently of newer readers.
                assert frozen["source_commit"] == plan["client_commit"]
                assert frozen["roles"]["primary"]["files"]["engine/clients/" + path] == pin
                assert sha((ROOT / path).read_bytes()) == pins[path]
                continue
            else:
                assert sha((ROOT / path).read_bytes()) == pin
            if path not in pins:
                assert group == "service_sources"
                assert frozen["roles"]["primary"]["files"]["source/" + path] == pin
            else:
                assert pins[path] == pin
    for role, pkg in roles.items():
        assert pkg["service_sources"] == reuse["service_sources"]
        assert pkg["binary"] == read(PHASE / "programs.json")[role]["engine"]
        assert plan["roles"][role]["manifest"] == pkg["parent"]
        for path, pin in reuse["service_sources"].items():
            assert plan["roles"][role]["files"]["source/" + path] == pin
        for path, pin in reuse["client_sources"].items():
            assert plan["roles"][role]["files"]["engine/clients/" + path] == pin
    assert migrations == {k: read(PHASE / ("migration-" + k + ".json")) for k in roles}
    assert read(PHASE / "packages.json") == {k: {n:v for n,v in p.items() if n != "manager"} for k,p in roles.items()}
    import runpy
    operator = read(HERE / "operator-sources.json")
    runpy.run_path(str(HERE / "operator_sources.py"))["verify"](operator)
    assert operator["source"] == plan["source_commit"]
    runpy.run_path(str(HERE / "host_copy.py"))["verify"](read(HERE / "host-copy.json"))
    conditions = runpy.run_path(str(HERE / "conditions.py"))
    assert conditions["inspect"]() == read(HERE / "conditions.json")
    probe = read(HERE / "packaged-reader-lease.json")
    log = gzip.decompress((HERE / "packaged-reader-samples.jsonl.gz").read_bytes())
    observations = [json.loads(row) for row in log.splitlines()]
    verify_lease_samples(probe, observations)
    assert probe["status"] == "COMPLETED" and probe["child_returncode"] == 0
    assert probe["nvml_session"]["worker_reaped"] and observations and not any(row["pids"] for row in observations)
    readers = read(HERE / "packaged-readers.json")
    module_tests = runpy.run_path(str(HERE / "packaged_readers.py"))
    module_tests["verify"](readers)
    # The shipped suite loads ClientContracts and all Responses tests.
    # The Chat receipt separately covers DemoContracts and DeadlineTests.
    import ast
    expected = set()
    for module, filename in (("test_chat_client", "tools/examples/test_chat_client.py"),
                             ("tools.serve_responses.test_stream_client", "tools/serve_responses/test_stream_client.py")):
        for cls in ast.parse(module_tests["contract"](filename).decode()).body:
            if not isinstance(cls, ast.ClassDef):
                continue
            if module == "test_chat_client" and cls.name != "ClientContracts":
                continue
            expected.update(f"{module}.{cls.name}.{method.name}" for method in cls.body
                            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))
                            and method.name.startswith("test_"))
    assert len(expected) == readers["python"]["tests"] == 305
    assert expected == set(readers["python"]["names"])
    assert all(readers["node"][v]["tests"] == 333 for v in ("6.34.0", "7.47.0"))
    print("Verified both sealed project tool flows, host installation, packaged readers, stored SSE and tenant isolation.")


def task_review(review, transitions):
    folder = PHASE.parent / "serve-combined-continuity-20261217"
    for field, filename in (("verification", "change-validation.json"),
                            ("preflight_sha256", "preflight.json"),
                            ("lease", "lease.json")):
        assert review[field] == sha((folder / filename).read_bytes())
    assert transitions == read(folder / "preflight.json")
    device = read(folder / "device.json")
    assert review["business"] == device["status"] == "PASS"
    assert review["previous_revision"] == device["publication"] == 792
    assert review["need_review"] == transitions["needs_review"] == 0
    assert review["model_starts"] == len(device["servers"]) == 5
    cases = read(folder / "tasks.json")
    assert review["transitions"] == len(cases) == len(transitions["transitions"]) == 6
    counts = [(folder / (case + "-read.jsonl")).read_bytes().splitlines()
              for case in cases]
    assert all(len(rows) == 1 for rows in counts)
    assert review["reads"] == len(cases) and review["repeated_reads"] == 0
    assert review["chat_requests"] == len(cases) * 2 == 12
    assert device["protected_unchanged"] and device["ports_free"]


def registered():
    record = read(PHASE / "issued.json")
    pub = record["publication"]
    prior = read(PHASE.parent / "serve-storage-guard-release-20261216/issued.json")["publication"]
    roles = read(HERE / "packages.json")
    assert record["status"] == "PASS" and pub["desired"] == "STOPPED"
    assert record["previous"] == prior and pub["publication_revision"] == prior["publication_revision"] + 2 == 794
    assert pub["engine"] == roles["primary"]["binary"] and pub["protected_files"] == 13 and pub["model_starts"] == 0
    for role,pkg in roles.items():
        assert pub[role] == pkg["manifest_sha256"] and prior[role] == pkg["parent"]
    transitions = read(HERE / "installed-task-transitions.json")
    review = record["project_task_review"]
    task_review(review, transitions)
    parallel = read(HERE / "parallel-source-work.json")
    assert record["parallel_source_work"] == parallel
    task, = (item for item in parallel if item["pr"] == review["pr"])
    assert task["commit"] == review["source"] and task["merge"] == review["merge"]
    from datetime import datetime
    dt = datetime.fromisoformat
    timing = record["phase_host_suite"]
    instant = dt(task["merged_at"])
    assert instant < dt(record["delivery_timing"]["registration"]["start"])
    from phase_history import windows, overlap_seconds
    jobs = windows(record["source_phase"], timing)
    overlap = any(begin <= instant <= end for begin, end in jobs)
    measured = record["delivery_timing"]
    interval = tuple(dt(measured["managed"][key]) for key in ("start", "end"))
    assert measured["managed_ci_overlap_seconds"] == overlap_seconds(interval, jobs)
    assert task["window"] == ("phase_ci" if overlap else "outside_measured_intervals")
    assert task["level"] == 2 and record["delivery_timing"]["managed_ci_overlap_seconds"] > 0
    assert task["affected_contracts"] == "SUCCESS"
    for label, row in (("previous", prior), ("candidate", pub)):
        assert transitions["manifests"][label] == {name: row[name] for name in roles}
    assert transitions["needs_review"] == 0 and len(transitions["transitions"]) == 6
    resource = read(HERE / "installed-resource.json")
    assert resource["issued"]["prepared"] and resource["empty_domain_removed"]
    assert resource["model_actions"] == 0 and resource["protected_files"] == pub["protected_files"]
    assert set(resource["issued"]["roles"]) == set(roles)
    for name, binding in resource["issued"]["roles"].items():
        assert binding["manifest"] == pub[name] and binding["version"] == 6 and binding["aware"]
        key = "source/tools/serve_recovery/resource_memory.py"
        assert binding["worker"] == read(HERE / "distribution-plan.json")["roles"][name]["files"][key]

    lease = read(HERE / "lease.json")
    samples = [json.loads(line) for line in gzip.decompress((HERE / "registration-samples.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0 and lease["nvml_session"]["worker_reaped"]
    assert len(samples) == record["monitored_registration"]["samples"] and not any(row["pids"] for row in samples)
    pr, phase, suite = record["manager_review"], record["source_phase"], record["phase_host_suite"]
    assert pr["state"] == "MERGED" and pr["mergeCommit"]["oid"] == phase["commit"] == roles["primary"]["manager"] and phase["checked"]
    assert pr["headRefOid"] == "a8fbf86431608891ee1a6b16868341abaf00b45d" and phase["commit"] == "389545e93ecaf46113274932813be566398f22e1"
    assert suite["total"] == suite["passed"] > 4239 and suite["failed"] == suite["skipped"] == 0
    assert len(record["pending_methods"]) == 12 and record["declared_methods"] == 219
    comparison = PHASE.parent / "serve-combined-continuity-20261217"
    import runpy
    replay = runpy.run_path(str(comparison / "verify.py"))
    replay["verify_extensions"]()
    replay["verify_packaged"]()
    assert record["exact_success_declarations"] == 217
    assert record["keyed_receipts"] == replay["read"](comparison / "success-audit.json.gz")["extra"]
    q = record["qualification"]
    assert q["capacity_starts"] == 4 and q["capacity_generations"] == 14
    assert q["capacity_http_requests"] == 52 and q["managed_http_requests"] == 8
    assert q["managed_starts"] == 2 and q["managed_generations"] == 4
    assert record["day"]["hours_executed"] == 0 and record["day"]["day_owned_by"] == "user"
    assert record["cold"]["checked"] and not record["cold"]["actually_executed"]
    import runpy
    assert record["distribution"]["changed_per_role"] == 13
    assert record["distribution"]["client_commit"] == record["runtime_source"] == read(HERE / "distribution-plan.json")["client_commit"]
    assert record["distribution"]["plan_sha256"] == sha((HERE / "distribution-plan.json").read_bytes())
    assert record["inherited_sdk_and_host_sources"] == sha((HERE / "source-reuse.json").read_bytes())
    operator = read(HERE / "operator-sources.json")
    assert all(item["plan"] == record[key]["plan_sha256"] for key, item in operator["entries"].items())
    assert record["cold"]["model_actions"] == 0
    assert not record["cold"]["host_filter_installed"] and not record["cold"]["host_units_modified"]
    readback = read(HERE / "operator-readback.json")
    assert readback["publication_revision"] == 794 and readback["result"]["source_verified"]
    assert readback["result"]["model_actions"] == 0 and readback["result"]["package"]["manifest_sha256"] == pub["primary"]
    assert readback["storage_ready"] and readback["available_bytes"] >= readback["minimum_bytes"]
    assert readback["minimum_bytes"] == record["day"]["minimum_evidence_free_bytes"]
    assert readback["operator_sha256"] == record["day"]["operator_sha256"]
    assert record["cold"]["limits"] == dict(starts=1, chats=3, probes=1,
                                             controls=2000, seconds=600)
    print("Verified rev794 stopped registration, independent rollback and checked operator entry.")


if __name__ == "__main__":
    managed()
    if sys.argv[1:] != ["managed"]:
        registered()
