"""Check native program, admission and SQLite task receipts offline."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PAIR = HERE.parent / "native-release-pair-20261228"
OLD = HERE.parent / "serve-tool-summary-continuity-20261223"
ISSUED = HERE.parent / "serve-tool-registration-20261224/issued.json"
ROLES = ("primary", "fallback")
sys.path.insert(0, str(ROOT))
from tools.ci import release_preflight
from tools.project_tasks import engine, migration, protocol, store


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return sha256(data).hexdigest()


def check_lease(name):
    receipt = read(HERE / name)
    assert receipt["released"] and receipt["status"] == "COMPLETED"
    assert receipt["child_returncode"] == 0 and receipt["lease_inherited_by_child"]
    assert receipt["compute_backend"] == "nvml" and not receipt["performance_acceptance"]
    nvml = receipt["nvml_session"]
    assert nvml["worker_reaped"] and nvml["worker_returncode"] == 0 and nvml["status"] == "OK"
    assert nvml["completed_queries"] == nvml["queries"] > 0
    assert all(protocol.checksum(digest) for digest in receipt["sha256"].values())


def check_quota(quota):
    assert quota["event"] == "server_destroyed" and quota["enabled"]
    assert quota["scope"] == "process_requested_cuda_bytes" and not quota["physical_ram_limit"]
    assert 0 < quota["peak_bytes"] <= quota["limit_bytes"]
    assert not any(quota[key] for key in (
        "poisoned", "charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes",
        "entries", "byte_rejections", "entry_rejections", "stream_rejections",
        "contract_failures", "backend_failures"))


def check_admission(row):
    estimate = {"primary": 118635525036, "light": 112086532404}[row["profile"]]
    headroom = 2 << 30
    threshold = estimate + headroom + (512 << 20)
    assert row["threshold"] == threshold
    samples = row["available"]
    times = row["sample_offsets_us"]
    assert len(times) == len(samples) >= 4 and times[0] == 0
    assert all(type(t) is int for t in times)
    assert all(b - a >= 1_000_000 for a, b in zip(times, times[1:]))
    assert times[-1] < 120_000_000
    assert row["wait_span_seconds"] == round(times[-1] / 1e6, 3)
    streak = 0
    for i, available in enumerate(samples):
        streak = streak + 1 if available >= threshold else 0
        assert (streak == 4) == (i == len(samples) - 1)
    memory = row["memory"]
    assert memory["enabled"] and memory["estimate"] == "allocation_budget_peak"
    assert memory["failure_policy"] == "stop_startup" and memory["source"] == "linux_global_mem_available"
    assert not memory["snapshot_is_reservation"] and not memory["hard_limit"]
    assert memory["headroom_mib"]["effective"] == 2048
    for phase in ("before_metadata", "before_allocations", "before_ready"):
        check = memory["checks"][phase]
        assert check["state"] == "admitted" and check["headroom_bytes"] == headroom
        assert check["estimate_bytes"] == (estimate if phase == "before_allocations" else None)
        assert check["required_bytes"] == (check["estimate_bytes"] or 0) + headroom
        assert check["required_bytes"] <= check["observed_available_bytes"] <= check["observed_total_bytes"]


def verify_capacity(packages):
    check_lease("lease.json")
    data = read(HERE / "capacity.json")
    prior = read(PAIR / "business.json")["combined"]
    assert data["prior_driver"] == prior["driver_sha256"]
    assert data["implementation_delta_sha256"] == prior["delta_sha256"]
    assert data["registered"] == 796 and data["protected"] == 20
    assert data["requested"] == "both" and not data["approved_for_deployment"]
    assert data["issued_sha256"] == sha(ISSUED.read_bytes())
    assert data["source_sha256"] == sha((ROOT / "docs/MODEL.md").read_bytes())
    combinations = [(r, p) for p in ("primary", "light") for r in ROLES]
    for row, (role, cap) in zip(data["rows"], combinations, strict=True):
        assert row["role"] == role and row["profile"] == cap
        program = packages["main" if role == "primary" else "reserve"]
        assert all(row[k] == program[k] for k in ("engine", "protocol", "ingress"))
        assert row["status"] == "PASS" and row["starts"] == 1 and row["model_exit"] == 0
        assert row["registered_unchanged"] and row["ports_free"]
        check_admission(row)
        check_quota(row["quota"])
        sdk = row["sdk"]
        assert sdk["official_python"] == prior["light"][role]["sdk"]["official_python"]
        assert sdk["source_sha256"] == data["source_sha256"] and sdk["capacity"] == cap
        assert sdk["transport"] == "https" and sdk["requests"] == 4 and sdk["model_requests"] == 2
        assert sdk["stored_matches"] and sdk["foreign_status"] == 404
        assert sdk["reason"] == "completed" and sdk["final_event"] == "response.completed"
        if cap == "primary":
            assert row["http_calls"] == 21 and row["model_requests"] == 5
            assert protocol.checksum(row["shell_sha256"])
            assert row["shell"] == {
                mode + action: 404 if action == "-foreign" else 200
                for mode in ("direct", "program")
                for action in ("", "-stored", "-replay", "-file", "-download", "-foreign")}
            actor = row["delegated"]
            assert actor["create_events"] == actor["replayed_events"] > 0
            assert actor["foreign"] == 404 and actor["requests"] == 4 and actor["generations"] == 1
        else:
            assert row["http_calls"] == 5 and row["model_requests"] == 2
    for key, limit, expected in (("starts", "maximum_starts", 4), ("http_calls", "maximum_public_requests", 52),
                                 ("model_requests", "maximum_generations", 14)):
        assert sum(row[key] for row in data["rows"]) == data[limit] == expected


def verify_pair(baseline):
    report = read(PAIR / "host.json")["verification"]["report"]
    plan = read(PAIR / "source.json")["plan"]
    pub = read(ISSUED)["publication"]
    prior = read(OLD / "baseline.json")
    assert baseline["cases"] == prior["cases"] and len(baseline["cases"]) == 6
    assert baseline["before"] == dict.fromkeys(baseline["cases"], "protocol_unsupported")
    assert baseline["previous_review"] == sha((OLD / "records.tar.gz").read_bytes())
    assert pub["publication_revision"] == 796 and pub["desired"] == "STOPPED"
    assert plan["needs_review"] == 6 and not report["deployment_authorized"]
    packages = baseline["packages"]
    maps = {}
    with tarfile.open(HERE / "records.tar.gz") as archive, tarfile.open(OLD / "records.tar.gz") as old:
        assert archive.extractfile("roles.diff").read() == old.extractfile("roles.diff").read()
        for key, pkg in packages.items():
            role = pkg["role"]
            raw = archive.extractfile(key + ".json").read()
            files = maps[key] = json.loads(raw)
            assert pkg["inventory"] == sha(raw)
            assert pkg["protocol"] == sha("".join(f"{k}:{files[k]}\n" for k in sorted(files)).encode())
            group = "previous" if key.startswith("old-") else "candidate"
            assert pkg["protocol"] == plan["bindings"][group][role]["protocol_sha256"]
            if group == "previous":
                assert pkg == prior["packages"][key[4:]] and pkg["manifest"] == pub[role]
                assert files == json.load(old.extractfile(key[4:] + ".json"))
            else:
                assert len(files) == 1215 and pkg["engine"] == report[role]["engine_sha256"]
                assert pkg["images_sha256"] == report[role]["images_sha256"]
                assert pkg["ingress"] == read(PAIR / "host.json")["images"][role]["control"]["files"]["bin/q4t-ingress"]
    for label in ("main", "reserve"):
        a, b = maps["old-" + label], maps[label]
        assert len(a.keys() - b.keys()) == 15
        delta = {k for k in b if a.get(k) != b[k]}
        assert len(delta) == 146 and not delta.intersection(engine.RUNTIME_FILES)
        assert all(b[k] == sha((ROOT / k).read_bytes()) for k in delta)
    assert maps["main"].keys() == maps["reserve"].keys()
    assert {k: v for k, v in maps["reserve"].items() if v != maps["main"][k]} == plan["retained_fallback_inputs"]
    checks = release_preflight.transition_report(plan["bindings"], {"previous": {k: pub[k] for k in ROLES}})
    assert checks["needs_review"] == 0 and len(checks["transitions"]) == 6
    assert all(row["status"] == "reviewed" for row in checks["transitions"])
    assert {(r["source"], r["target"]) for r in plan["transitions"]} == {
        (r["source"], r["target"]) for r in checks["transitions"]}
    return checks["transitions"]


def verify_writers(baseline, grants):
    reports = read(HERE / "contracts.json")
    versions = read(ROOT / migration.REGISTRY)["releases"]
    for key, commit in (("main", "bfc065262a56b5f8eaf221b8659a49e5d1eb0fde"), ("before", baseline["source_commit"])):
        writer, = [row for row in versions if row.get("source_commit") == commit]
        report = reports[key]
        assert writer["archive_sha256"] == sha((HERE / "source-history.tar.gz").read_bytes())
        assert writer["evidence"] == str((HERE / "source-history.tar.gz").relative_to(ROOT))
        assert store.digest(writer["runtime_sources"]) == report["source_sha256"] == baseline["runtime_digests"][key]
        changed = {migration.REGISTRY, protocol.REGISTRY}
        if key == "main":
            changed.add("tools/examples/chat_client.py")
        assert {k for k, v in engine.sources().items() if writer["runtime_sources"][k] != v} == changed
        with tarfile.open(HERE / "source-history.tar.gz") as archive:
            for name, digest in writer["runtime_sources"].items():
                assert digest == sha(archive.extractfile(key + "/source/" + name).read())
        assert report["registered_edges"] == len(report["tests"]) == 6
        assert report["unregistered_reverse_denied"] and report["ambiguous_rejected"]
        assert {g["release"] for g in grants} == set(report["tests"])
        for text in report["tests"].values():
            assert text.count(" ... ok") == 9 and "Ran 9 tests" in text and text.endswith("OK\n")
        upgrade = report["upgrade"]
        assert upgrade["verified_snapshot"] and upgrade["repeated_tool_reads"] == 0
        assert upgrade["altered_source"] == "runtime_unsupported"
        assert {r["before"] for r in upgrade["tasks"].values()} == {
            "REQUEST_UNKNOWN", "TOOL_UNKNOWN", "COMPLETED", "TOOLS_PENDING"}
        assert all(r["before"] == r["after"] for r in upgrade["tasks"].values())
    grants = [row for row in read(ROOT / protocol.REGISTRY)["releases"]
              if row["evidence"] == str((HERE / "records.tar.gz").relative_to(ROOT))]
    assert len(grants) == 6 and {g["release"] for g in grants} == set(reports["main"]["tests"])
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


def verify_tasks(baseline, grants):
    check_lease("migration-lease.json")
    report = read(HERE / "migration.json")
    assert report["driver_sha256"] == sha((HERE / "device.py").read_bytes())
    assert report["status"] == "PASS" and report["publication"] == 796
    assert report["protected_unchanged"] and report["protected_files"] == 13 and report["ports_free"]
    assert not report["attempt_one"]["accepted"]
    steps = (("old-main", 2), ("old-reserve", 2), ("reserve", 3), ("main", 4), ("reserve", 1))
    assert len(report["servers"]) == report["starts_limit"] == len(steps)
    assert sum(s["completed"] for s in report["servers"].values()) == report["chat_limit"] == 12
    packages = baseline["packages"]
    for i, (label, count) in enumerate(steps):
        row = report["servers"][f"step-{i}"]
        assert row["role"] == label and row["completed"] == count
        assert row["ingress"] == packages[label]["ingress"]
        server, = row["servers"]
        assert server["binary"] == packages[label]["engine"] and server["protocol"] == packages[label]["protocol"]
        assert server["ready_after_tasks"] and server["exit"] == 0
        check_quota(row["quota"])
    assert set(report["tasks"]) == set(baseline["cases"])
    for case, task in report["tasks"].items():
        first, last = baseline["cases"][case]
        def ref(label):
            group = "previous" if label.startswith("old-") else "candidate"
            return group + "/" + packages[label]["role"]
        grant, = [g for g in grants if g["source"] == ref(first) and g["target"] == ref(last)]
        assert grant["release"] == task["release"]
        assert task["reader_source"] == store.digest(engine.sources())
        if first.startswith("old-"):
            assert task["source_release"] == "pr1655-main-bfc065262"
            assert task["writer_source"] == baseline["runtime_digests"]["main"]
        else:
            assert task["source_release"] == "current" and task["writer_source"] == task["reader_source"]
        assert task["previous_state"] == "TOOLS_PENDING" and task["writer_exit"] == -9
        assert task["repeated_apply_unchanged"] and task["served_model"] == "qwen3.8-flash-next"
        assert all(counter == 1 for counter in task["original_counters"].values())
        assert task["events"] == (
            "run preflight_started preflight_result request response plan tool_started tool_result "
            "migration run history preflight_started preflight_result request response final").split()
        assert task["final"] == dict(state="COMPLETED", outcome="ANSWERED", runs=2, preflight_checks=2,
                                     requests=2, tool_attempts=1, saved_tool_results=1, migrations=1,
                                     read_repetitions=0, remaining_requests=0, remaining_tools=0)
        assert protocol.checksum(task["answer_sha256"]) and protocol.checksum(task["read_sha256"])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    evidence = read(HERE / "baseline.json")
    log = (HERE / "targeted.log").read_text()
    assert "Ran 56 tests" in log and log.endswith("OK\n")
    reviewed = verify_pair(evidence)
    verify_capacity(evidence["packages"])
    verify_writers(evidence, reviewed)
    verify_tasks(evidence, reviewed)
    print("Verified four capacity runs, two prior writers and six interrupted read-only task transitions.")
