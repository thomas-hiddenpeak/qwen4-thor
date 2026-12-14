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
from capacity_actor import check_http, READER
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


def main():
    freeze = HERE
    previous = HERE.parent / "serve-inference-contract-release-20261214"
    scope = read(freeze / "native.json")
    old = read(previous / "registration/packages.json")
    issued = read(previous / "issued.json")["publication"]
    builds, device, lease = (read(HERE / (name + ".json")) for name in ("programs", "device", "lease"))
    assert scope["registered_revision"] == issued["publication_revision"] == device["previous"] == 782
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert device["lease_sha256"] == digest((HERE / "lease.json").read_bytes())
    distribution = read(HERE / "distribution-plan.json")
    assert distribution["source_commit"] == scope["source_commit"]
    assert distribution["publication_revision"] == issued["publication_revision"]
    changes = {"engine/clients/" + name for name in (
        "tools/examples/chat_client.py", "tools/examples/js/chat_client.mjs",
        "tools/serve_responses/stream_client.py", "tools/serve_responses/stream_client.mjs",
        "tools/serve_responses/stream_client.d.mts")}
    changes.update({
        "engine/source/tools/evalscope/gpu_exclusive.py",
        "source/tools/evalscope/gpu_exclusive.py",
        "source/tools/serve_recovery/child.py",
        "source/tools/serve_recovery/cold_authority.py",
        "source/tools/serve_recovery/controller.py",
        "source/tools/serve_recovery/device_domain.py",
        "source/tools/serve_recovery/host_entry.py",
        "source/tools/serve_recovery/outer_runtime.py",
        "source/tools/serve_recovery/profile_controller.py",
        "source/tools/serve_recovery/profile_memory.py",
        "source/tools/serve_recovery/profile_migration.py",
        "source/tools/serve_recovery/resource_client.py",
        "source/tools/serve_recovery/resource_compat.py",
        "source/tools/serve_recovery/service.py",
    })
    for role, row in distribution["roles"].items():
        assert row["manifest"] == issued[role] and len(row["files"]) == 203
        assert set(row["changes"]) == changes
        for name in changes:
            path = name.removeprefix("engine/clients/").removeprefix("engine/").removeprefix("source/")
            if path == "tools/serve_recovery/profile_migration.py":
                assert row["files"][name] == "ee1604b93c93cda999c9c6b911f4b35e5a96f358237dbd960d3daaca581da09c"
                assert digest((ROOT / path).read_bytes()) != row["files"][name]
            else:
                assert digest((ROOT / path).read_bytes()) == row["files"][name]
    pair = read(HERE / "packages.json")
    transitions = read(HERE / "transitions.json")
    assert transitions["needs_review"] == len(transitions["transitions"]) == 6
    assert transitions["preview_sha256"] == digest(
        (HERE.parent / "serve-object-write-budget-20261215/preview.json").read_bytes())
    before_migration, after_migration = read(HERE / "before.json"), read(HERE / "after.json")
    for role, peer in (("primary", "fallback"), ("fallback", "primary")):
        assert before_migration[role] == dict(extend=False, remove=False, chat=False, file_inputs=True)
        assert after_migration[role] == dict(extend=True, remove=False, chat=True, file_inputs=True)
        permit = read(HERE / ("migration-" + role + ".json"))
        assert permit["manager"] == digest((ROOT / "tools/serve_recovery/profile_migration.py").read_bytes())
        assert permit["target"] == pair[role]["manifest_sha256"] != permit["peer"] == pair[peer]["manifest_sha256"]
        assert permit["previous"] == issued[role] == pair[role]["parent"]
        assert set(permit["declined"]) == {"reverse", "auto_forward", "auto_reverse"}
        assert all("automatic recovery cannot lose or add features" in err for err in permit["declined"].values())
        assert len(permit["automatic_peer_sha256"]) == 64 and permit["malformed_refused"]
        assert pair[role]["binary"] == builds[role]["engine"]
        assert pair[role]["ingress_sha256"] == builds[role]["ingress"]
        assert len(pair[role]["service_sources"]) == 14
        for name, sha in pair[role]["service_sources"].items():
            assert digest((ROOT / name).read_bytes()) == sha
        for name, sha in pair[role]["client_files"].items():
            assert digest((ROOT / name).read_bytes()) == sha
        support = read(HERE / "support.json")[role]
        assert support["selected_receipt"] == pair[role]["native_build_sha256"]
        assert support["probe_runs"] == 0 and support["inherited_from"] == issued[role]
        for name, sha in support["unchanged_probe_sources"].items():
            assert digest((ROOT / name).read_bytes()) == sha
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
        assert plan["actor_sha256"] == digest((HERE / "capacity_actor.py").read_bytes())
        assert plan["issued_sha256"] == digest((previous / "issued.json").read_bytes())
        protected = {Path(n).relative_to("build/service-native-state").parts[0]
                     for n in plan["protected"] if n.startswith("build/service-native-state/")}
        assert {"ledger.json", "client-access", "client-limits", "client-usage", "outer-recovery",
                "service-publication", "version-selection", "profile-selection"} <= protected
        assert len(plan["protected"]) == 20 and len({x["engine"] for x in builds.values()}) == 2
        for role, version, parent in (("primary", 219, 217), ("fallback", 218, 216)):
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
            assert len(program["selected_options"]) == 33 and program["compiler_steps"] > 1000
            assert program["selected_options"]["Q4T_BUILD_TESTS"] == "OFF" and program["selected_options"]["CMAKE_BUILD_TYPE"] == "Release"
            assert frozen["source_bundle_sha256"] == digest((freeze / (role + "-source.bundle")).read_bytes())
            assert m["container_source"] == digest((ROOT / "src/server/file_video_container.h").read_bytes())
            assert "src/server/file_video_container.h" in frozen["changed_sources"]
            assert len(frozen["changed_sources"]) == {"primary": 375, "fallback": 482}[role] and frozen["parent"] == old[role]["native_source"]
            assert m["ingress"] == program["ingress"] != old[role]["ingress_sha256"]
            preflight = program["preflight"]
            assert preflight["candidate_engine"] == program["engine"] == m["engine"] != program["parent_engine"] == old[role]["binary"]
            assert preflight["candidate_protocol"] == program["protocol"] == m["protocol"] == frozen["protocol"]
            assert preflight["registered_protocol"] == old[role]["protocol"]
            assert len(preflight["schemas"]) == 11 and {
                k for k, r in preflight["schemas"].items() if r["changed"]} == {
                "schemas/config.json", "schemas/openapi.json", "schemas/message.json"}
            assert pins["runtime_workers"] == program["workers"] == m["workers"] == read(HERE / "worker-selection.json")[role]["standalone"]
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
                assert j["model_requests"] == sdk["model_requests"] == 2 and j["http_calls"] == sdk["requests"] + 1
                calls += j["http_calls"]
                generations += j["model_requests"]
            assert len(set(v["negative_controls"])) == len(v["negative_controls"]) == 2 * (21 + len(sdk))
    assert calls == device["public_requests"] == 20 and generations == device["model_requests"] == 8
    assert device["starts"] == 4
    print("Verified two production binaries, four capacities and 20 public requests.")


if __name__ == "__main__":
    main()
