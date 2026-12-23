"""Check the replacement engines, original capacity results and profile bindings."""
import gzip
import importlib.util
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / "serve-native-continuity-20261223"
# Reuse the registered-parent contract without rewriting its historical verifier.
# The helpers read the evidence for this pair, under the same repository root.
spec = importlib.util.spec_from_file_location("capacity", PRIOR / "verify.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
audit.HERE = HERE
read, digest = audit.read, audit.digest
ledger, profile_live_reuse = audit.ledger, audit.profile_live_reuse


def check_changes(plan, programs):
    parent = read(PRIOR / "native-plan.json")
    assert plan["source_commit"] == "a418e88a3e15774a457419bfb10e5f936ba4e7e4"
    assert len(plan["changes"]) == 353
    inputs = plan["preview"]["changes"]
    old = parent["preview"]["changes"]
    assert inputs.keys() == old.keys()
    changed = {path for path, pin in inputs.items() if old[path] != pin}
    assert changed == {"include/q4t/server/responses_compaction.h",
                       "src/server/responses_execution_compaction.cpp",
                       "src/server/responses_compaction.cpp"}
    assert plan["preview"]["retained_fallback_inputs"] == parent["preview"]["retained_fallback_inputs"]
    for role, program in programs.items():
        prior = read(PRIOR / "programs.json")[role]
        assert program["protocol"] != prior["protocol"]
        assert program["engine"] != prior["engine"]
        assert program["workers"] == prior["workers"]
        assert program["ingress"] == "597e5c80b88819936390d10dcc9b3f87f687751f03311e2d6cf591931b52b439"
        assert program["ingress"] != prior["ingress"]
        assert program["source"] != prior["source"]
        assert program["parent_manifest"] == prior["parent_manifest"]


def check_admission(programs, jobs):
    failed = read(HERE / "insufficient.json")
    assert failed["inputs"] == programs and failed["lease_status"] == "COMMAND_FAILED"
    assert failed["last_pids"] == [] and failed["worker_reaped"]
    assert failed["nvml_queries"] > 0
    assert [entry["profile"] for entry in failed["primary"]] == ["primary", "light"]
    for entry in failed["primary"]:
        assert entry["status"] == "PASS" and entry["role"] == "primary"
        assert entry["engine"] == programs["primary"]["engine"]
        assert entry["ports_free"] and entry["registered_unchanged"] and entry["model_exit"] == 0
        audit.shutdown(entry["quota"])
    job = failed["execution"]
    assert job["role"] == "fallback" and job["profile"] == "primary"
    assert job["status"] == "INCOMPLETE" and job["model_exit"] == 1
    assert job["registered_unchanged"] and job["ports_free"]
    assert failed["checkpoint"]["checkpoint"] == "before_allocations"
    rejected = failed["checkpoint"]["admission"]
    assert rejected["state"] == "startup_memory_insufficient"
    assert rejected["observed_available_bytes"] < rejected["required_bytes"] == 120783008684
    attempts = [json.loads(line) for line in (HERE / "available.jsonl").read_bytes().splitlines()]
    assert all(a["monotonic"] < b["monotonic"] for a, b in zip(attempts, attempts[1:]))
    for role in ("primary", "fallback"):
        for cap in ("primary", "light"):
            current = jobs[role][cap]["before_allocations"]
            assert current["state"] == "admitted"
            assert current["required_bytes"] == (120783008684 if cap == "primary" else 114234016052)
            assert current["headroom_bytes"] == rejected["headroom_bytes"] == 2147483648
            assert current["observed_available_bytes"] >= current["required_bytes"]
            window = [r for r in attempts if r["role"] == role and r["cap"] == cap]
            assert len(window) >= 4
            for sample in window[-4:]:
                assert sample["available"] >= sample["threshold"] == current["required_bytes"] + 512 * 2**20


def main():
    freeze = HERE
    previous = HERE.parent / "serve-combined-delivery-20261217"
    scope = read(freeze / "native.json")
    old = read(previous / "registration/packages.json")
    issued = read(previous / "issued.json")["publication"]
    builds, device, lease = (read(HERE / (name + ".json")) for name in ("programs", "device", "lease"))
    assert scope["registered_revision"] == issued["publication_revision"] == device["previous"] == 794
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert device["lease_sha256"] == digest((HERE / "lease.json").read_bytes())

    sources = read(HERE / "native-plan.json")
    assert sources["source_commit"] == scope["source_commit"] == (HERE / "base.txt").read_text().strip()
    assert digest((HERE / "native-plan.json").read_bytes()) == (
        "61dd8d0ab5bae5f4925f95a1638ea09b1f9ecec436700d94792199cff83bc5f5")
    check_changes(sources, builds)
    preview = sources["preview"]
    assert preview["mode"] == "independent" and preview["source_count"] == preview["fallback_source_count"] == 1159
    assert len(preview["changes"]) == 130 and len(preview["retained_fallback_inputs"]) == 3
    assert not preview["removed_inputs"] and not preview["candidate_packages_verified"]
    assert preview["needs_review"] == len(preview["transitions"]) == 6
    for name, pin in preview["changes"].items():
        assert digest((ROOT / name).read_bytes()) == pin, name
    assert set(issued) >= set(builds) == {"primary", "fallback"}
    for role in builds:
        audit.verify_build(role, builds[role], scope["roles"][role], sources)
    audit.check_permits(builds, old)
    history = read(PRIOR / "history.json")
    assert history.keys() == builds.keys()
    assert digest((PRIOR / "history.json").read_bytes()) == (
        "72238ea1e2c821811f9376613ea10e9d27f19eb2d02dd1157e3309b382a1ad55")
    prior = previous / "capacity.wire.tar.gz"
    calls = generations = 0
    with tarfile.open(HERE / "capacity.wire.tar.gz") as data, tarfile.open(prior) as original:
        def raw(name):
            return data.extractfile(name).read()
        def item(name):
            return json.loads(raw(name))
        jobs, plan = item("executions.json"), item("plan.json")
        samples = [json.loads(line) for line in raw("nvml-queries.jsonl").splitlines()]
        audit.verify_lease_samples(lease, samples)
        check_admission(builds, jobs)
        assert plan["registered"] == 794 and plan["programs"] == builds
        assert plan["driver_sha256"] == digest((HERE / "capacity.py.txt").read_bytes())
        assert plan["shell_sha256"] == digest((HERE / "business.py.txt").read_bytes())
        pids = {j["pid"] for group in jobs.values() for j in group.values()}
        assert len(pids) == 4 and {pid for row in samples for pid in row["pids"]} == pids
        assert not samples[-1]["pids"] and device["pid_samples"] == len(samples)
        assert plan["actor_sha256"] == digest((audit.ACTOR_ROOT / "capacity_actor.py").read_bytes())
        assert plan["issued_sha256"] == digest((previous / "issued.json").read_bytes())
        protected = {Path(n).relative_to("build/service-native-state").parts[0]
                     for n in plan["protected"] if n.startswith("build/service-native-state/")}
        assert {"ledger.json", "client-access", "client-limits", "client-usage", "outer-recovery",
                "service-publication", "version-selection", "profile-selection"} <= protected
        assert len(plan["protected"]) == 20 and len({x["engine"] for x in builds.values()}) == 2
        for role, version, parent in (("primary", 231, 227), ("fallback", 230, 226)):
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
            assert program["source_inventory"] == frozen["inventory"] and program["inputs"] == frozen["inputs"] == 1159
            assert program["settings_sha256"] == frozen["settings_sha256"]
            assert len(program["selected_options"]) == 33
            assert program["selected_options"]["Q4T_BUILD_TESTS"] == "OFF" and program["selected_options"]["CMAKE_BUILD_TYPE"] == "Release"
            assert frozen["source_bundle_sha256"] == digest((freeze / (role + "-source.bundle")).read_bytes())
            assert m["container_source"] == digest((ROOT / "src/server/file_video_container.h").read_bytes())
            assert set(preview["changes"]) <= set(frozen["changed_sources"])
            assert len(frozen["changed_sources"]) == 353 and frozen["parent"] == old[role]["native_source"]
            assert m["ingress"] == program["ingress"] != old[role]["ingress_sha256"]
            preflight = program["preflight"]
            assert preflight["candidate_engine"] == program["engine"] == m["engine"] != program["parent_engine"] == old[role]["binary"]
            assert preflight["candidate_protocol"] == program["protocol"] == m["protocol"] == frozen["protocol"]
            assert preflight["registered_protocol"] == old[role]["protocol"]
            assert len(preflight["schemas"]) == 11
            assert {k for k, row in preflight["schemas"].items() if row["changed"]} == {
                "schemas/application.json", "schemas/response.json", "schemas/openapi.json"}
            assert pins["retain_workers"] is True and pins["client_recovery"] is True
            assert pins["ingress"] == program["ingress"]
            assert program["workers"] == m["workers"] == read(previous / "programs.json")[role]["workers"]
            assert v["migration_reader"] == digest((ROOT / "tools/serve_recovery/profile_migration.py").read_bytes())
            assert v["reader"] == digest((ROOT / "tools/serve_recovery/profile_live_reuse.py").read_bytes())
            for cap in ("primary", "light"):
                before = history[role][cap]
                assert before["old_sha256"] == old[role]["profile_sha256"][cap]
                versions = before["versions"]
                assert len(versions) == (168 if role == "primary" else 167)
                assert versions[0] == pins["parent"]
                assert before["alias_version"] == "q4t-profile-business-v" + str(parent - 10)
                assert before["alias_version"] in versions
                assert versions.count(profile_live_reuse.AGENT_RECORD_FORMAT) == 2
                assert versions[-1] == "q4t-profile-business-v23"
                prefix = role + "/" + cap + "/"
                sdk = item(prefix + "sdk.json")
                wire = json.loads(gzip.decompress(raw(prefix + "http.json.gz")))
                audit.check_http(wire, sdk)
                audit.reject_wrong_caller(wire, sdk)
                j, obs = jobs[role][cap], m["witnesses"][cap]
                assert j["status"] == "PASS" and j["ports_free"] and j["registered_unchanged"]
                assert j["model_exit"] == 0 and j["starts"] == 1 and j["pid"] == obs["model_pid"]
                assert sdk == obs["customer"] == device["programs"][role][cap]
                assert sdk["transport"] == "https" and sdk["official_python"] == ("2.8.1" if role == "primary" else "2.33.0")
                assert sdk["reader_sha256"] == plan["sdk_actor_sha256"] == digest((ROOT / audit.READER).read_bytes())
                stream_path = (ROOT / audit.READER).with_name("stream_client.py")
                assert sdk["stream_reader_sha256"] == digest(stream_path.read_bytes())
                caps = item(prefix + "capabilities.wire")
                assert caps["model_aliases"] == [] and pins["client_recovery"] is True
                audit.check_recovery(caps, original, role, prefix)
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
                assert plan["delegated_sha256"] == digest((HERE.parent / "serve-responses-group-20261215/delegated.py").read_bytes())
                if cap == "primary":
                    payload = raw(prefix + "delegated.json.gz")
                    observed = audit.verify_delegated(json.loads(gzip.decompress(payload)))
                    assert j["delegated"] == dict(observed, wire_sha256=digest(payload))
                    assert j["model_requests"] == 5 and j["http_calls"] == 21
                    assert j["shell_sha256"] == digest(raw(prefix + "business.json"))
                    audit.citations(role, item(prefix + "business.json"), issued)
                else:
                    assert j["delegated"] is None
                    assert j["model_requests"] == 2 and j["http_calls"] == 5
                audit.shutdown(j["quota"])
                calls += j["http_calls"]
                generations += j["model_requests"]
            assert len(set(v["negative_controls"])) == len(v["negative_controls"]) == 2 * (47 + len(sdk))
    assert calls == device["public_requests"] == 52 and generations == device["model_requests"] == 14
    assert device["starts"] == 4
    print("Verified two production binaries, four capacities and 52 TLS requests with tool summary changes and clean shutdown.")


if __name__ == "__main__":
    main()
