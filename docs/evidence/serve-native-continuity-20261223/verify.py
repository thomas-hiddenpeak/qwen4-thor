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
sys.path.insert(0, str(HERE.parent / "serve-responses-group-20261215"))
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


def compressed(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def shutdown(q):
    assert q["event"] == "server_destroyed" and q["enabled"] and not q["poisoned"]
    assert q["physical_ram_limit"] is False and q["peak_bytes"] > 0
    for name in ("charged_bytes", "live_bytes", "pending_bytes", "unknown_bytes", "entries",
                 "byte_rejections", "entry_rejections", "stream_rejections", "contract_failures", "backend_failures"):
        assert q[name] == 0, name


def citations(role, summary, issued):
    record = compressed(role + "-citations.json.gz")
    assert record["report"] == summary
    assert [p["status"] for p in summary["requests"]] == [200] * 5 + [404] + [200] * 5 + [404]
    assert len({row["owner"] for row in summary["answers"]}) == 2
    wire = record["wire"]
    for name, answer in zip(("direct", "program"), summary["answers"], strict=True):
        assert answer["label"] == name
        body = wire[name + "-download.wire"]
        assert body == "rev" + str(issued["publication_revision"]) + "-" + issued["primary"][:12]
        assert digest(body.encode()) == answer["sha256"]
        stored = json.loads(wire[name + "-stored.wire"])
        text = stored["output"][-1]["content"][0]
        assert text["annotations"] == [answer["ref"]] and text["text"] == answer["url"]
        cite = answer["ref"]
        assert cite["type"] == "container_file_citation" and cite["container_id"] == answer["owner"]
        assert text["text"][cite["start_index"]:cite["end_index"]] == "sandbox:/mnt/data/" + cite["filename"]
        assert json.loads(wire[name + "-file.wire"])["id"] == cite["file_id"]
        for suffix in (".wire", "-replay.wire"):
            events = [json.loads(l[5:]) for l in wire[name + suffix].splitlines()
                      if l.startswith("data:") and l[5:].strip() != "[DONE]"]
            assert events[-1]["type"] == "response.completed"
            assert events[-1]["response"]["output"] == stored["output"]


def verify_build(role, program, frozen, plan):
    record = read(HERE / (role + "-build.json"))
    info = record["export"]
    fresh = record["production"]
    assert info["files"] == info["exported_files"] == plan["roles"][role]["files"] == 5959
    assert info["source_commit"] == fresh["source"] == frozen["source"]
    assert info["parent"] == frozen["parent"] == plan["roles"][role]["parent"]
    assert info["sha256"] == plan["roles"][role]["candidate_sha256"]
    assert set(frozen["changed_sources"]) == plan["changes"].keys()
    assert fresh["inventory"] == frozen["inventory"]
    assert fresh["graphs"] == record["graphs"] and len(fresh["graphs"]) == 8
    assert fresh["programs"]["q4t"] == program["engine"]
    assert fresh["programs"]["q4t-ingress"] == program["ingress"]
    log = gzip.decompress((HERE / (role + "-build.log.gz")).read_bytes())
    assert digest(log) == fresh["build_log_sha256"] == program["build_log_sha256"]
    assert b"warning:" not in log.lower() and b"warning #" not in log.lower()
    for target in fresh["graphs"]:
        assert b"executable " + target.replace("_", "-").encode() in log
    previous = HERE.parent / "serve-combined-delivery-20261217"
    prior = read(previous / (role + "-incremental.json"))["unchanged_files"]
    assert len(prior) == 6
    retained = {name for name, pin in prior.items() if fresh["programs"][name] != pin}
    assert retained == program["retained_helpers"].keys() == {
        "q4t-guardian", "q4t-cuda-probe", "q4t-live-webrtc"}
    for name in retained:
        assert program["retained_helpers"][name] == {
            "issued": prior[name], "compiled": fresh["programs"][name]}
    assert all(prior[name] == pin for name, pin in program["workers"].items())
    support = read(HERE / "support.json")[role]
    assert support["inputs_verified"] == 86 and len(support["changed_sources"]) == 10
    assert all(row["normalized_equal"] and row["commands"] > 0 for row in support["graphs"].values())
    assert support["ingress"] == program["ingress"]
    assert program["protocol"] == plan["preview"]["bindings"]["candidate"][role]["protocol_sha256"]


def check_recovery(current, previous, role, prefix):
    from tools.serve_recovery import profile_migration as migration

    old = json.loads(previous.extractfile(prefix + "capabilities.wire").read())
    forward = profile_live_reuse.client_recovery_capabilities(old)
    forward["protocol_source_sha256"] = current["protocol_source_sha256"]
    assert ledger.canonical(forward) == ledger.canonical(current)
    restored = profile_live_reuse.client_recovery_capabilities(current, reverse=True)
    restored["protocol_source_sha256"] = old["protocol_source_sha256"]
    assert ledger.canonical(restored) == ledger.canonical(old)
    contracts = []
    for item in (old, current):
        fields = dict(item)
        del fields["protocol_source_sha256"]
        contracts.append(migration.semantic_capabilities(fields))
    assert migration.explicit_extension(*contracts)
    assert not migration.explicit_extension(*reversed(contracts))
    assert current["responses"]["computer"]["automatic_execution"] is False
    assert current["responses"]["computer"]["executor"] == "client"
    assert current["responses"]["output_items"].count("computer_call") == 1
    for field, value in (("automatic_execution", 0), ("executor", "hosted")):
        altered = copy.deepcopy(current)
        altered["responses"]["computer"][field] = value
        try:
            migration.semantic_capabilities(altered)
        except ledger.LedgerError:
            continue
        raise AssertionError(f"{role} accepted an invalid computer action")


def check_permits(builds, previous):
    from tools.serve_recovery import profile_migration as migration

    reports = {role: read(HERE / (role + "-registry.json")) for role in builds}
    for role, peer in (("primary", "fallback"), ("fallback", "primary")):
        report = reports[role]
        assert report["parent"] == previous[role]["manifest_sha256"]
        assert report["role"] == role and report["model_starts"] == 0
        assert set(report["rejected"]) == {
            "automatic_upgrade", "implicit_upgrade", "explicit_downgrade", "automatic_downgrade"}
        assert all("without an explicit qualified extension" in error
                   for error in report["rejected"].values())
        allowed = report["accepted"]
        assert set(allowed) == {"explicit_upgrade", "automatic_peer", "explicit_peer"}
        grant = allowed["explicit_upgrade"]
        reverse = reports[peer]["accepted"]["explicit_upgrade"]
        assert grant["format"] == migration.VOICE_FORMAT and grant["automatic"] is False
        assert grant["from_registry"] != grant["to_registry"] != reverse["to_registry"]
        for name, permit in allowed.items():
            assert ledger.HASH.fullmatch(permit["sha256"])
            if name != "explicit_upgrade":
                assert permit["automatic"] is (name == "automatic_peer")
                assert permit["format"] == migration.FORMAT
                for field in ("registry", "identity"):
                    assert permit["from_" + field] == grant["to_" + field]
                    assert permit["to_" + field] == reverse["to_" + field]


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
        "eb9ec42cedf5ade0c4be6f8aa5a7e5f1789f3f12e5433411879c1eae08f5450a")
    preview = sources["preview"]
    assert preview["mode"] == "independent" and preview["source_count"] == preview["fallback_source_count"] == 1159
    assert len(preview["changes"]) == 130 and len(preview["retained_fallback_inputs"]) == 3
    assert not preview["removed_inputs"] and not preview["candidate_packages_verified"]
    assert preview["needs_review"] == len(preview["transitions"]) == 6
    for name, pin in preview["changes"].items():
        assert digest((ROOT / name).read_bytes()) == pin, name
    assert set(issued) >= set(builds) == {"primary", "fallback"}
    for role in builds:
        verify_build(role, builds[role], scope["roles"][role], sources)
    check_permits(builds, old)
    history = read(HERE / "history.json")
    assert history.keys() == builds.keys()
    assert digest((HERE / "history.json").read_bytes()) == (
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
        verify_lease_samples(lease, samples)
        assert plan["registered"] == 794 and plan["programs"] == builds
        assert plan["driver_sha256"] == digest((HERE / "capacity.py.txt").read_bytes())
        assert plan["shell_sha256"] == digest((HERE / "business.py.txt").read_bytes())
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
        for role, version, parent in (("primary", 229, 227), ("fallback", 228, 226)):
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
            assert len(frozen["changed_sources"]) == 348 and frozen["parent"] == old[role]["native_source"]
            assert m["ingress"] == program["ingress"] != old[role]["ingress_sha256"]
            preflight = program["preflight"]
            assert preflight["candidate_engine"] == program["engine"] == m["engine"] != program["parent_engine"] == old[role]["binary"]
            assert preflight["candidate_protocol"] == program["protocol"] == m["protocol"] == frozen["protocol"]
            assert preflight["registered_protocol"] == old[role]["protocol"]
            assert len(preflight["schemas"]) == 11
            assert {k for k, row in preflight["schemas"].items() if row["changed"]} == {
                "schemas/application.json", "schemas/response.json", "schemas/openapi.json"}
            assert pins["retain_workers"] is True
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
                assert caps["model_aliases"] == [] and pins["client_recovery"] is True
                check_recovery(caps, original, role, prefix)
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
                    observed = verify_delegated(json.loads(gzip.decompress(payload)))
                    assert j["delegated"] == dict(observed, wire_sha256=digest(payload))
                    assert j["model_requests"] == 5 and j["http_calls"] == 21
                    assert j["shell_sha256"] == digest(raw(prefix + "business.json"))
                    citations(role, item(prefix + "business.json"), issued)
                else:
                    assert j["delegated"] is None
                    assert j["model_requests"] == 2 and j["http_calls"] == 5
                shutdown(j["quota"])
                calls += j["http_calls"]
                generations += j["model_requests"]
            assert len(set(v["negative_controls"])) == len(v["negative_controls"]) == 2 * (47 + len(sdk))
    assert calls == device["public_requests"] == 52 and generations == device["model_requests"] == 14
    assert device["starts"] == 4
    print("Verified two production binaries, four capacities and 52 TLS requests with client recovery declarations and clean shutdown.")


if __name__ == "__main__":
    main()
