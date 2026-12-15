"""Independently read the two production builds and the four original TLS traces."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
ACTOR_ROOT = HERE.parent / "serve-reader-provider-release-20261215"
sys.path.insert(0, str(ACTOR_ROOT))
from capacity_actor import check_http, READER
from delegated import verify as verify_delegated
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_recovery import ledger, profile_live_reuse


def read(path):
    return json.loads(path.read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def reject_wrong_caller(wire, sdk):
    mutated = copy.deepcopy(wire)
    dispatch = json.loads(mutated["dispatch"]["body"])
    dispatch["output"][1]["caller"]["caller_id"] = sdk["child"]
    mutated["dispatch"]["body"] = json.dumps(dispatch)
    try:
        check_http(mutated, sdk)
    except AssertionError:
        return
    raise AssertionError("Mismatched project tool caller accepted")


def verify_build(role, program, preview, frozen):
    report = HERE / (role + "-incremental.json")
    record = read(report)
    assert program["build_log_sha256"] == digest(report.read_bytes())
    assert record["parent"] == program["parent_engine"] != record["engine"] == program["engine"]
    assert record["source"] == frozen["source"] and record["source_manifest"] == frozen["inventory"]
    assert record["before"] == preview["bindings"]["previous"][role]["protocol_sha256"]
    assert record["after"] == preview["bindings"]["candidate"][role]["protocol_sha256"]
    assert record["changed"] == preview["changes"]
    for path, sha in record["changed"].items():
        assert digest((ROOT / path).read_bytes()) == sha
    assert len(record["graphs"]) == 8 and record["parent_lib"] != record["lib"]
    assert record["unchanged_files"] == dict(program["workers"], **{"q4t-ingress": program["ingress"]})
    rebuilt = record["built"]
    assert rebuilt.keys() == record["affected"].keys() and len(rebuilt) == program["recompiled"]
    assert not rebuilt.keys() & record["retained"].keys()
    assert record["loaded"] == len(rebuilt) + len(record["retained"]) + 1
    assert sum(key.startswith("CMakeFiles/q4t_server.dir/") for key in
               (rebuilt.keys() | record["retained"].keys())) == record["server_objects"] == 527
    identity = "generated/q4t/server/chat_protocol_identity.h"
    assert {k for group in record["affected"].values() for k in group} == set(record["changed"]) | {identity}
    assert sum(identity in group for group in record["affected"].values()) == 7
    result = read(HERE / (role + "-linked.json"))
    assert result["role"] == role and result["engine"] == record["engine"]
    assert result["libraries"]["libq4t_server.a"] == record["lib"]
    log = (HERE / (role + "-linked.log")).read_bytes()
    assert digest(log) == result["log"]
    lines = log.decode().splitlines()
    assert lines[-1] == "61 tests, 61 passed, 0 failed, 0 skipped"
    assert len(set(result["cases"])) == len(lines) - 1 == 61
    assert {"[PASS] " + name for name in result["cases"]} == set(lines[:-1])
    assert len(result["objects"]) == 10 + 1
    for name, file, count in (("serve-response-replay-content-20261215", "check.py", 61),
                              ("serve-message-terminal-20261215", "views.py", 22)):
        ref = HERE.parent / name
        expected = ref / "after.json"
        assert len(read(expected)) == count
        assert result["reopens"][name] == dict(records=count, expected=digest(expected.read_bytes()),
                                                driver=digest((ref / file).read_bytes()))


def verify_interrupted_attempt():
    failed = read(HERE / "first-attempt.json")
    assert failed["status"] == "COMMAND_FAILED" and failed["worker_reaped"]
    assert failed["http_status"] == 503 and failed["error"] == "constraint_step_timeout"
    assert failed["capacity"] == "fallback/light" and failed["observations"] > 0
    assert set(failed["jobs"]) == {"primary/primary", "primary/light", "fallback/primary", "fallback/light"}
    for key, job in failed["jobs"].items():
        assert job["status"] == ("INCOMPLETE" if key == failed["capacity"] else "PASS")
        assert job["model_exit"] == 0 and job["ports_free"] and job["registered_unchanged"]


def main():
    verify_interrupted_attempt()
    freeze = HERE
    previous = HERE.parent / "serve-guardian-readers-20261215"
    scope = read(freeze / "native.json")
    old = read(previous / "registration/packages.json")
    issued = read(previous / "issued.json")["publication"]
    builds, device, lease = (read(HERE / (name + ".json")) for name in ("programs", "device", "lease"))
    assert scope["registered_revision"] == issued["publication_revision"] == device["previous"] == 788
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert device["lease_sha256"] == digest((HERE / "lease.json").read_bytes())
    distribution = read(HERE / "distribution-plan.json")
    assert distribution["source_commit"] == scope["source_commit"]
    assert distribution["publication_revision"] == issued["publication_revision"]
    changes = {"engine/clients/tools/" + name for name in (
        "examples/chat_client.py", "examples/js/chat_client.mjs",
        "serve_responses/stream_client.py", "serve_responses/stream_client.mjs",
        "serve_responses/stream_client.d.mts")}
    for role, row in distribution["roles"].items():
        assert row["manifest"] == issued[role] and len(row["files"]) == 203
        assert set(row["changes"]) == changes
        for name in changes:
            path = name.removeprefix("engine/clients/").removeprefix("engine/").removeprefix("source/")
            assert digest((ROOT / path).read_bytes()) == row["files"][name]
    pair = read(HERE / "packages.json")
    transitions = read(HERE / "transitions.json")
    assert transitions["needs_review"] == len(transitions["transitions"]) == 6
    assert transitions["preview_sha256"] == digest(
        (HERE / "preview.json").read_bytes())
    assert transitions["manifests"]["previous"] == {r: issued[r] for r in pair}
    assert transitions["manifests"]["candidate"] == {r: p["manifest_sha256"] for r, p in pair.items()}
    preview = read(HERE / "preview.json")
    assert preview["bindings"] == transitions["bindings"]
    assert len(preview["changes"]) == 8 and len(preview["retained_fallback_inputs"]) == 3
    for role, peer in (("primary", "fallback"), ("fallback", "primary")):
        permit = read(HERE / ("migration-" + role + ".json"))
        assert permit["manager"] == digest((ROOT / "tools/serve_recovery/profile_migration.py").read_bytes())
        assert permit["target"] == pair[role]["manifest_sha256"] != permit["peer"] == pair[peer]["manifest_sha256"]
        assert permit["previous"] == issued[role] == pair[role]["parent"]
        assert set(permit["verified"]) == {"reverse", "auto_forward", "auto_reverse"}
        assert all(len(value) == 64 for value in permit["verified"].values())
        assert len(permit["automatic_peer_sha256"]) == 64 and permit["malformed_refused"]
        assert pair[role]["binary"] == builds[role]["engine"]
        assert pair[role]["ingress_sha256"] == builds[role]["ingress"]
        assert set(pair[role]["service_sources"]) == {
            k.removeprefix("source/") for k in changes if k.startswith("source/")
        } | {"tools/serve_recovery/profile_live_reuse.py"}
        for name, sha in pair[role]["service_sources"].items():
            assert digest((ROOT / name).read_bytes()) == sha
        for name, sha in pair[role]["client_files"].items():
            assert digest((ROOT / name).read_bytes()) == sha
        support = read(HERE / "support.json")[role]
        assert support["selected_receipt"] == pair[role]["native_build_sha256"]
        assert support["probe_runs"] == 0 and support["inherited_from"] == issued[role]
        assert support["inputs_verified"] == 86
        assert support["original_receipt"] == old[role]["native_build_sha256"]
        assert support["unchanged"]["ingress_sha256"] == builds[role]["ingress"]
        assert set(support["unchanged"]) == {
            "guardian_sha256", "device_control_sha256", "cuda_probe_sha256", "ingress_sha256"}
        sdk_reference = HERE.parent / "serve-agent-probabilities-20261215/sdk.json.gz"
        sdk_blob = (HERE / (role + "-sdk.json.gz")).read_bytes()
        rows = json.loads(gzip.decompress(sdk_blob))
        assert rows == json.loads(gzip.decompress(sdk_reference.read_bytes()))
        states = [v[0] for suite in rows.values() for case in suite.values() for v in case.values()]
        assert len(rows) == 6 and len(states) == 190
        assert states.count("completed") == 110 and states.count("rejected") == 80
        assert read(HERE / "readers.json")[role] == dict(
            manifest=pair[role]["manifest_sha256"], clients=pair[role]["client_files"],
            result=digest(sdk_blob), ref=digest(sdk_reference.read_bytes()),
            sdks=sorted(rows), completed=110, rejected=80)
        verify_build(role, builds[role], preview, scope["roles"][role])
    calls = generations = 0
    with tarfile.open(HERE / "capacity.wire.tar.gz") as data:
        def raw(name):
            return data.extractfile(name).read()
        def item(name):
            return json.loads(raw(name))
        jobs, plan = item("executions.json"), item("plan.json")
        samples = [json.loads(line) for line in raw("nvml-queries.jsonl").splitlines()]
        verify_lease_samples(lease, samples)
        pids = {j["pid"] for group in jobs.values() for j in group.values()}
        assert len(pids) == 4 and {pid for row in samples for pid in row["pids"]} == pids
        assert not samples[-1]["pids"] and device["pid_samples"] == len(samples)
        assert plan["actor_sha256"] == digest((ACTOR_ROOT / "capacity_actor.py").read_bytes())
        assert plan["issued_sha256"] == digest((previous / "issued.json").read_bytes())
        protected = {Path(n).relative_to("build/service-native-state").parts[0]
                     for n in plan["protected"] if n.startswith("build/service-native-state/")}
        assert {"ledger.json", "client-access", "client-limits", "client-usage", "outer-recovery",
                "service-publication", "version-selection", "profile-selection"} <= protected
        assert len(plan["protected"]) == 20 and len({x["engine"] for x in builds.values()}) == 2
        for role, version, parent in (("primary", 223, 221), ("fallback", 222, 220)):
            program = builds[role]
            frozen = scope["roles"][role]
            m = read(HERE / (role + "-material.json"))
            v = read(HERE / (role + "-verification.json"))
            pins = profile_live_reuse.INTEGRATED_RELEASES["q4t-profile-business-v" + str(version)]
            assert pins["parent"] == "q4t-profile-business-v" + str(parent)
            assert pins["acceptance"] == v["acceptance"] == digest((HERE / (role + "-material.json")).read_bytes())
            assert pins["reviewed"] == v["profile_hashes"] and v["status"] == "PASS"
            assert m["previous_manifest"] == old[role]["manifest_sha256"] == program["parent_manifest"] == issued[role]
            assert m["frozen"] == scope["source_commit"] and m["source"] == frozen["source"] == program["source"]
            assert program["source_inventory"] == frozen["inventory"] and program["inputs"] == frozen["inputs"] == 1152
            assert program["settings_sha256"] == frozen["settings_sha256"]
            assert len(program["selected_options"]) == 33 and program["recompiled"] == 400
            assert program["selected_options"]["Q4T_BUILD_TESTS"] == "OFF" and program["selected_options"]["CMAKE_BUILD_TYPE"] == "Release"
            assert frozen["source_bundle_sha256"] == digest((freeze / (role + "-source.bundle")).read_bytes())
            assert m["container_source"] == digest((ROOT / "src/server/file_video_container.h").read_bytes())
            assert set(preview["changes"]) <= set(frozen["changed_sources"])
            assert len(frozen["changed_sources"]) == 56 and frozen["parent"] == old[role]["native_source"]
            assert m["ingress"] == program["ingress"] == old[role]["ingress_sha256"]
            preflight = program["preflight"]
            assert preflight["candidate_engine"] == program["engine"] == m["engine"] != program["parent_engine"] == old[role]["binary"]
            assert preflight["candidate_protocol"] == program["protocol"] == m["protocol"] == frozen["protocol"]
            assert preflight["registered_protocol"] == old[role]["protocol"]
            assert len(preflight["schemas"]) == 11
            assert not any(row["changed"] for row in preflight["schemas"].values())
            assert pins["retain_workers"] is True
            assert program["workers"] == m["workers"] == read(HERE.parent / "serve-reader-provider-release-20261215/programs.json")[role]["workers"]
            assert v["migration_reader"] == digest((ROOT / "tools/serve_recovery/profile_migration.py").read_bytes())
            assert v["reader"] == digest((ROOT / "tools/serve_recovery/profile_live_reuse.py").read_bytes())
            for cap in ("primary", "light"):
                prefix = role + "/" + cap + "/"
                sdk = item(prefix + "sdk.json")
                wire = json.loads(gzip.decompress(raw(prefix + "http.json.gz")))
                check_http(wire, sdk)
                reject_wrong_caller(wire, sdk)
                j, obs = jobs[role][cap], m["witnesses"][cap]
                assert j["status"] == "PASS" and j["ports_free"] and j["registered_unchanged"]
                assert j["model_exit"] == 0 and j["starts"] == 1 and j["pid"] == obs["model_pid"]
                assert sdk == obs["customer"] == device["programs"][role][cap]
                assert sdk["transport"] == "https" and sdk["official_python"] == ("2.8.1" if role == "primary" else "2.33.0")
                assert sdk["reader_sha256"] == plan["sdk_actor_sha256"] == digest((ROOT / READER).read_bytes())
                stream_path = (ROOT / READER).with_name("stream_client.py")
                assert sdk["stream_reader_sha256"] == digest(stream_path.read_bytes())
                caps = item(prefix + "capabilities.wire")
                assert caps["model_aliases"] == []
                assert caps["file_inputs"]["native_video"]["containers"] == ["mp4", "webm", "mov", "mkv"]
                legacy = caps["chat"]["legacy_tools"]
                assert legacy["parallel"] is True and legacy["parallel_default"] is False
                assert legacy["parallel_response"] == "tool_calls" and legacy["parallel_result_role"] == "tool"
                assert j["engine"] == program["engine"] and j["protocol"] == program["protocol"]
                assert obs["retained_profile_sha256"] == old[role]["profile_sha256"][cap]
                assert obs["lease_cleanup"] and obs["lease_sha256"] == device["lease_sha256"]
                assert ledger.digest(obs) == pins["witnesses"][cap]
                assert obs["sdk_sha256"] == j["customer_sha256"] == digest(raw(prefix + "sdk.json"))
                assert obs["wire_sha256"] == j["wire_sha256"] == digest(raw(prefix + "http.json.gz"))
                for key, name in (("configuration","settings.wire"), ("capabilities","capabilities.wire"), ("normalized_arguments","process-arguments.json")):
                    assert j[key] == digest(raw(prefix + name))
                settings = item(prefix + "settings.wire")
                assert settings["runtime"]["mtp_enabled"] == (cap == "primary")
                quota = settings["cuda_allocation_quota"]
                assert quota["enabled"] and quota["effective_limit_bytes"] > 0 and quota["physical_ram_limit"] is False
                assert item(prefix + "capabilities.wire")["protocol_source_sha256"] == program["protocol"]
                assert sdk["model_requests"] == 2 and sdk["requests"] == 4
                assert plan["delegated_sha256"] == digest((HERE / "delegated.py").read_bytes())
                if cap == "primary":
                    payload = raw(prefix + "delegated.json.gz")
                    observed = verify_delegated(json.loads(gzip.decompress(payload)))
                    assert j["delegated"] == dict(observed, wire_sha256=digest(payload))
                    assert j["model_requests"] == 3 and j["http_calls"] == 9
                else:
                    assert j["delegated"] is None
                    assert j["model_requests"] == 2 and j["http_calls"] == 5
                calls += j["http_calls"]
                generations += j["model_requests"]
            assert len(set(v["negative_controls"])) == len(v["negative_controls"]) == 2 * (22 + len(sdk))
    assert calls == device["public_requests"] == 28 and generations == device["model_requests"] == 10
    assert device["starts"] == 4
    print("Verified two production binaries, four capacities and 28 public requests.")


if __name__ == "__main__":
    main()
