"""Replay the preserved queue, storage and client observations without a GPU."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REGISTERED = HERE.parent / "serve-responses-group-20261215"
EVAL = HERE.parent / "serve-eval-sampling-memory-20261216"
LIMIT = 2 << 30  # One live storage worker's address-space reservation.
TARGETS = (
    "responses_jobs_uncertain_finish_releases_input_but_keeps_ownership",
    "responses_jobs_unknown_begin_drops_payload_before_reconciliation",
    "responses_jobs_stop_during_transfer_retrieves_drained_identity",
    "responses_output_checkpoint_distinguishes_unknown_and_local_timeout",
)


def read(name, folder=HERE):
    blob = (folder / name).read_bytes()
    return json.loads(gzip.decompress(blob) if name.endswith(".gz") else blob)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def builds(thor, previous, intermediate, final):
    packages = read("registration/packages.json", REGISTERED)
    published = read("issued.json", REGISTERED)["publication"]
    assert published["publication_revision"] == 790 and published["desired"] == "STOPPED"
    sources = read("sources.json.gz", EVAL)
    staged = read("candidate.json.gz")
    for role in ("primary", "fallback"):
        package, host = packages[role], thor["roles"][role]
        inc = read(role + "-incremental.json", REGISTERED)
        assert host["manifest"] == package["manifest_sha256"] == published[role]
        assert host["protocol"] == package["protocol"] == inc["after"]
        assert host["engine"] == package["binary"] == inc["engine"]
        assert sha(sources[role]) == host["sources"] == inc["source_manifest"]
    base = json.loads(sources["primary"])
    inc = read("primary-incremental.json", REGISTERED)
    libs = read("primary-linked.json", REGISTERED)["libraries"]
    pins = inc["built"] | inc["retained"] | libs
    deps = read("dependencies.json")
    assert deps["checked"] == 631 and len(deps["source"]) == 102
    assert len({row["engine"] for row in (previous, intermediate, final)}) == 3
    for batch, size, text in (
        (previous, 3, sources["candidate"]),
        (intermediate, 4, staged["intermediate/sources.json"]),
        (final, 5, staged["identity/generated/q4t/server/chat_protocol_sources.json"]),
    ):
        assert batch["sources"] == len(base) == 1152 and len(batch["changed"]) == size
        assert batch["prior"] == published["engine"] != batch["engine"]
        assert batch["prior_protocol"] == inc["after"] != batch["protocol"]
        assert batch["prior_server"] == libs["libq4t_server.a"] != batch["server"]
        assert sha(text) == batch["source_manifest"]
        assert json.loads(text) == base | {k: v[1] for k, v in batch["changed"].items()}
        assert deps["source"] == deps["depfiles"] == sorted(batch["objects"])
        assert len(batch["retained"]) == 18
        assert all(pins[k] == v for k, v in batch["retained"].items())
        for key, (old, new) in batch["changed"].items():
            assert base[key] == old != new
    assert len(intermediate["reused"]) == 21 and not final["reused"]
    for obj, value in intermediate["reused"].items():
        assert value == previous["objects"][obj] == intermediate["objects"][obj]
    assert set(final["changed"]) == {
        "include/q4t/server/responses_jobs.h", "include/q4t/server/responses_execution.h",
        "src/server/responses_execution.cpp", "src/server/responses_jobs.cpp",
        "src/server/chat_generation.cpp",
    }
    for key, (old, new) in final["changed"].items():
        assert old == json.loads(sources["fallback"])[key]
        assert new == sha((ROOT / key).read_text())


def contracts(drivers, previous, intermediate, final):
    unit = read("unit.json")
    logs = unit["logs"]
    tests = (ROOT / "tests/server_responses_jobs_test.cpp").read_text()
    mid = tests.replace(drivers["checkpoint.cpp"], "")
    start = mid.index("Q4T_TEST(" + TARGETS[0] + ")")
    end = mid.index("Q4T_TEST(" + TARGETS[2] + ")")
    assert "".join(mid[start:end].split()) == "".join(drivers["test-unknown.cpp"].split())
    before = (mid[:start] + drivers["test-unknown.cpp"] + mid[end:]).replace(
        drivers["test-shutdown.cpp"], "")
    for name, native, jobs in (("before-build.json", previous, before),
                               ("intermediate/after-build.json", intermediate, mid),
                               ("after-build.json", final, tests)):
        row = unit["builds"][name]
        assert row["linked"]["libq4t_server.a"] == native["server"]
        assert row["changed"] == {k: v[1] for k, v in native["changed"].items()}
        for file, digest in row["test_sources"].items():
            if file == "server_responses_jobs_test.cpp":
                assert sha(jobs) == digest
            elif file == "entry.cpp":
                assert sha(drivers[file]) == digest
            elif file == "responses_jobs.cpp":
                assert row["changed"]["src/server/" + file] == digest
            else:
                folder = "tests" if file.endswith("_test.cpp") else "src/server"
                assert sha((ROOT / folder / file).read_text()) == digest
    red = logs["before.log"].splitlines()
    assert [s[7:] for s in red if s.startswith("[FAIL] ")] == list(TARGETS[:2])
    assert red[-1] == "2 tests, 0 passed, 2 failed, 0 skipped"
    assert logs["unit.status"].strip() == "0"
    for prefix, n, added in (("intermediate/", 41, 3), ("", 16, 4)):
        selected = logs[prefix + "selected"].splitlines()
        assert len(set(selected)) == len(selected) == n
        assert set(TARGETS[:added]).issubset(selected)
        output = logs[prefix + "after.log"].splitlines()
        assert output[-1] == f"{n} tests, {n} passed, 0 failed, 0 skipped"
        assert [s for s in output[:-1] if not s.startswith("[q4t][http] ")] == [
            "[PASS] " + key for key in selected]
    audit = json.loads(logs["inventory.log"])
    assert audit["inventory_current"] and not audit["errors"]
    assert audit["reviewed_source_anchors"] == 1455 and audit["mutation_checks"] == 41
    assert "assert len(owned)==1" in logs["business.log"]
    assert "before_job['optional_memory_reserved_bytes']" in logs["retry.log"]
    assert "'type': 'background_execution_interrupted'" in logs["final.log"]
    assert "closed 1" in logs["finish.log"]


def flag(capture, key):
    args = capture["flags"]
    assert args.count(key) == 1
    return args[args.index(key) + 1]


def leases(records, drivers, thor, intermediate, final):
    plans = [json.loads(drivers[name]) for name in ("plan.json", "retry-plan.json")]
    plans += [read("final-plan.json"), read("finish-plan.json")]
    assert thor["arch"] == "aarch64" and "Thor" in thor["model"] and thor["exclusive_released"]
    assert records["finish"]["lease"] == read("finish-lease.json")
    assert len({rec["observation"]["pid"] for rec in records.values()}) == 4
    for idx, label in enumerate(("first", "retry", "fault", "finish")):
        record, plan = records[label], plans[idx]
        cap, lease = record["observation"], record["lease"]
        engine = intermediate if idx < 2 else final
        assert plan["level"] == 2 and plan["source"] == drivers["base.txt"].strip()
        assert plan.get("cumulative_start_limit", 1) == idx + 1
        assert not (plan["cold"] or plan["performance"] or plan["shared_service_actions"])
        assert cap["engine"] == engine["engine"] == plan["engine"]
        assert cap["protocol"] == engine["protocol"]
        assert cap["registered"] == thor["roles"]["primary"]["manifest"]
        assert cap["protected_before"] == 13 and cap["registered_unchanged"]
        assert cap["exit"] == 0 and cap["starts"] == plan["model_starts"] == 1
        assert 0 < cap["ready"] < cap["elapsed"] < plan["alarm_seconds"] <= 360
        assert flag(cap, "--host") == "127.0.0.1"
        assert flag(cap, "--background-max-input-mib") == "1"
        assert flag(cap, "--object-io-timeout-ms") == "3000"
        assert len(cap["requests"]) == (1, 3, 5, 6)[idx] <= plan["max_business_http"]
        assert lease["status"] == ("COMPLETED" if idx == 3 else "COMMAND_FAILED")
        assert lease["child_returncode"] == (0 if idx == 3 else 1)
        assert lease["compute_backend"] == "nvml" and not lease["performance_acceptance"]
        session = lease["nvml_session"]
        assert session["status"] == session["shutdown"]["status"] == "OK"
        assert session["worker_reaped"] and session["worker_returncode"] == 0
        assert session["completed_queries"] == session["queries"] > 0
        assert thor["cleanup"][label] == dict(process_gone=True, monitor_gone=True,
                                               ports_closed=True, policy_removed=True)
        assert "[q4t] shutdown complete (0 in-flight remaining)" in record["trace"]
        if idx in (1, 2):
            pause = cap["pause"]
            assert pause["checked_parent"] == cap["pid"] != pause["pid"] == cap["object_pid"]
            assert pause["verified_exe"] and pause["verified_private_directory"]
            assert 0 < pause["elapsed"] < 10
        else:
            assert "pause" not in cap
        assert {r["name"] for r in cap["requests"]} == {
            k for k in record["wire"] if k.endswith(".wire")}
        for req in cap["requests"]:
            text = record["wire"][req["name"]]
            assert len(text.encode()) == req["bytes"] and sha(text) == req["sha256"]


def ledger(snapshot):
    store, jobs = snapshot["storage"], snapshot["jobs"]
    live = store["workers_started"] - store["workers_reaped"]
    assert live in (0, 1) and jobs["state"] == "ready"
    assert snapshot["ready"] == 200 and snapshot["request_body_bytes"] == 0
    other = snapshot["optional_memory_reserved_bytes"] - live * LIMIT - jobs["input_reserved_bytes"]
    assert other == LIMIT
    return other


def accounting(records):
    for label in ("retry", "fault"):
        cap = records[label]["observation"]
        snapshots = cap["observations"]
        detailed = [x for x in snapshots if "ready" in x]
        assert [x["label"] for x in detailed] == ["baseline", "running", "post-drain"]
        remainder = {x["label"]: ledger(x) for x in detailed}
        base, busy, held = [x["jobs"] for x in detailed]
        assert not (base["owned"] or base["input_bytes"] or base["input_reserved_bytes"])
        assert busy["owned"] == busy["running"] == 1 and busy["uncertain"] == 0
        assert (busy["input_bytes"], busy["input_reserved_bytes"]) == (3416, 46362)
        assert held["owned"] == held["uncertain"] == 1
        assert not any(held[k] for k in ("running", "queued", "input_bytes", "input_reserved_bytes"))
        if label == "retry":
            assert detailed[-1]["storage"]["state"] == "backoff"
            assert detailed[-1]["optional_memory_reserved_bytes"] == LIMIT
        else:
            assert cap["accounting"] == remainder
            last = snapshots[-1]
            assert last["storage"]["workers_started"] == 2 and last["storage"]["workers_reaped"] == 1
            assert last["storage"]["state"] == "ready"
            assert not any(last["jobs"][k] for k in (
                "owned", "running", "queued", "uncertain", "input_bytes", "input_reserved_bytes"))
    end = records["finish"]["observation"]
    assert end["ready_after"] and not end["failures"]
    samples = [x for x in end["observations"] if "ready" in x]
    assert [x["label"] for x in samples] == ["baseline", "final"]
    for snapshot in samples:
        ledger(snapshot)
        assert snapshot["optional_memory_reserved_bytes"] == 2 * LIMIT
        assert snapshot["jobs"]["recovery_scanned"]
        assert not any(snapshot["jobs"][k] for k in (
            "owned", "running", "queued", "uncertain", "recovered", "interrupted",
            "recovery_pending", "input_bytes", "input_reserved_bytes", "recovery_errors"))


def exchange(record, name, client, path, method="GET", status=200):
    key = name + ".wire"
    req, = (r for r in record["observation"]["requests"] if r["name"] == key)
    assert (req["client"], req["method"], req["path"], req["status"]) == (client, method, path, status)
    data = json.loads(record["wire"][key])
    if status == 404:
        assert data["error"]["code"] == "object_not_found" and "output" not in data
    return data


def business(records):
    root = "/v1/responses"
    new, resumed = records["fault"], records["finish"]
    for label in ("first", "retry", "fault"):
        exchange(records[label], "missing", "alpha", root + "/resp_" + "0"*32, status=404)
    for label, status, reason in (("retry", 502, "response_parse_failed"),
                                  ("fault", 504, "object_commit_unknown")):
        run = records[label]
        request = json.loads(run["wire"]["alpha-request.json"])
        assert request["store"] and request["background"] and request["temperature"] == 0
        queued = exchange(run, "alpha", "alpha", root, "POST")
        assert queued["status"] == "queued"
        rid = queued["id"]
        path = root + "/" + rid
        started = exchange(run, "started-0", "alpha", path)
        assert started["id"] == rid and started["status"] == "in_progress"
        assert f"[q4t][http] trace_id={rid} status={status} error={reason}" in run["trace"]
        failure, = (s for s in run["trace"] if f" id={rid} event=end " in s)
        assert f" released=1 outcome=error reason={reason} " in failure
    assert not any("response_parse_failed" in s for s in new["trace"])
    chat = exchange(new, "beta-chat", "beta", "/v1/chat/completions", "POST")
    choice, = chat["choices"]
    assert choice["message"]["content"] == "42" and choice["finish_reason"] == "stop"
    ends = [s for s in new["trace"] if " event=end " in s]
    assert len(ends) == 2 and ends[0] == failure
    assert f" id={chat['id']} event=end " in ends[1] and " released=1 outcome=success " in ends[1]
    original = exchange(new, "interrupted", "alpha", path)
    assert original["id"] == rid and original["status"] == "failed"
    assert original["error"]["code"] == "server_error"
    assert original["error"]["type"] == "background_execution_interrupted"
    first, second = new["observation"], resumed["observation"]
    assert second["previous_id"] == rid and second["diagnostic"] == failure
    assert first["pid"] == second["previous_pid"] != second["pid"]
    assert first["engine"] == second["engine"]
    assert flag(first, "--object-store-dir") == flag(second, "--object-store-dir")
    for name in ("original", "stable"):
        assert exchange(resumed, name, "alpha", path) == original
        assert new["wire"]["interrupted.wire"] == resumed["wire"][name + ".wire"]
    exchange(resumed, "beta-foreign", "beta", path, status=404)
    request = json.loads(resumed["wire"]["beta-request.json"])
    assert request["background"] and request["store"] and "157" in request["input"]
    queued = exchange(resumed, "beta", "beta", root, "POST")
    assert queued["status"] == "queued" and queued["id"] != rid
    beta = root + "/" + queued["id"]
    completed = exchange(resumed, "completed", "beta", beta)
    assert completed["status"] == "completed" and completed["id"] == queued["id"]
    message, = completed["output"]
    assert message["role"] == "assistant" and message["status"] == "completed"
    text, = message["content"]
    assert text["type"] == "output_text" and text["text"] == "157"
    assert completed["usage"]["output_tokens"] > 0
    exchange(resumed, "alpha-foreign", "alpha", beta, status=404)
    success, = (s for s in resumed["trace"] if " event=end " in s)
    assert f" id={queued['id']} event=end " in success and " released=1 outcome=success " in success


def rejects(check, records):
    try:
        check(records)
    except AssertionError:
        return
    raise AssertionError("Corrupted observation accepted")


def main():
    if not __debug__:
        raise RuntimeError("Verification needs assertions enabled")
    thor, drivers = read("thor.json"), read("drivers.json.gz")
    prior = read("native.json", EVAL)
    mid, final = read("intermediate-native.json"), read("native.json")
    builds(thor, prior, mid, final)
    contracts(drivers, prior, mid, final)
    records = read("http.json.gz")
    leases(records, drivers, thor, mid, final)
    accounting(records)
    business(records)
    # Challenge the semantic checks independently from file and body digests.
    broken = deepcopy(records)
    held, = (s for s in broken["fault"]["observation"]["observations"] if s["label"] == "post-drain")
    held["jobs"]["input_bytes"] = 3416
    rejects(accounting, broken)
    for phase, file, value, wrong in (
        ("fault", "interrupted.wire", "background_execution_interrupted", "response_parse_failed"),
        ("finish", "completed.wire", '"157"', '"158"'),
    ):
        broken = deepcopy(records)
        raw = broken[phase]["wire"]
        raw[file] = raw[file].replace(value, wrong)
        rejects(business, broken)
    print("L2 Thor: 2 original regressions, 41 intermediate and 16 final contracts, "
          "3 failed drivers preserved, 6 follow-up HTTP, 3 negative controls")


if __name__ == "__main__":
    main()
