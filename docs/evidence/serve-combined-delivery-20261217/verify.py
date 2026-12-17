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


def verify_build(role, program, preview, frozen):
    report = HERE / (role + "-incremental.json")
    record = read(report)
    assert program["build_log_sha256"] == digest(report.read_bytes())
    assert record["parent"] == program["parent_engine"] != record["engine"] == program["engine"]
    assert record["source"] == frozen["source"] and record["source_manifest"] == frozen["inventory"]
    assert record["before"] == preview["bindings"]["previous"][role]["protocol_sha256"]
    assert record["after"] == preview["bindings"]["candidate"][role]["protocol_sha256"]
    expected = dict(preview["changes"])
    if role == "fallback":
        for path, change in preview["updated_fallback_inputs"].items():
            expected[path] = change["after"]["sha256"]
    assert record["changed"] == expected
    for path, sha in preview["changes"].items():
        assert digest((ROOT / path).read_bytes()) == sha
    assert len(record["graphs"]) == 8 and record["parent_lib"] != record["lib"]
    support = read(HERE / "support.json")[role]
    extra = {"q4t-" + key.removesuffix("_sha256").replace("_", "-"): pin
             for key, pin in support["unchanged"].items()}
    assert record["unchanged_files"] == {**program["workers"], **extra}
    assert set(extra) | {"q4t-ingress"} == set(support["graphs"])
    assert all(x["normalized_equal"] and x["commands"] > 0 for x in support["graphs"].values())
    assert len(support["changed_sources"]) == 6
    assert record["rebuilt_ingress"] == program["ingress"] == support["ingress"]
    assert record["rebuilt_sip"] == program["workers"]["q4t-live-sip"]
    rebuilt = record["built"]
    assert rebuilt.keys() == record["affected"].keys() and len(rebuilt) == program["recompiled"]
    assert not rebuilt.keys() & record["retained"].keys()
    assert len(rebuilt) == 451 and len(record["retained"]) == 99
    assert sum(key.startswith("CMakeFiles/q4t_server.dir/") for key in
               (*rebuilt, *record["retained"])) == record["server_objects"] == 528
    identity = "generated/q4t/server/chat_protocol_identity.h"
    checks = compressed("build-checks.json.gz")
    assert checks["parents"][role]["engine"] == program["parent_engine"]
    assert checks["parents"][role]["inventory"] == record["selection"]
    deps = checks["dependencies"][role]
    assert deps.keys() == rebuilt.keys()
    assert {name for items in deps.values() for name in items} == set(record["changed"])
    assert all("warning:" not in checks[key][role].lower() for key in ("ingress", "configure"))
    assert sum(identity in group for group in record["affected"].values()) == 7
    result = read(HERE / (role + "-linked.json"))
    assert result["role"] == role and result["engine"] == record["engine"]
    assert result["libraries"]["libq4t_server.a"] == record["lib"]
    assert set(record["rebuilt"]) == {"libq4t_server.a"}
    for library, pin in record["rebuilt"].items():
        assert result["libraries"][library] == pin
    log = (HERE / (role + "-linked.log")).read_bytes()
    assert digest(log) == result["log"]
    lines = log.decode().splitlines()
    assert lines[-1] == "93 tests, 93 passed, 0 failed, 0 skipped"
    passed = [line[7:] for line in lines if line.startswith("[PASS] ")]
    assert len(set(result["cases"])) == len(passed) == 93
    assert set(passed) == set(result["cases"]) and len(result["objects"]) == 28
    assert {"responses_program_api_inline_document_and_video_are_frozen",
            "batch_api_lost_commit_ack_recovers_original_owner_once",
            "responses_program_api_forced_choice_keeps_its_scope_after_execution"} <= set(passed)
    build = compressed("build-checks.json.gz")
    export = build["exports"][role]
    assert export["files"] == export["exported_files"] == 5886
    assert export["source_commit"] == program["source"] and export["parent"] == frozen["parent"]
    assert "Ran 85 tests" in build["manager"] and build["manager"].strip().endswith("OK")
    assert "93 tests, 92 passed, 1 failed, 0 skipped" in build["initial"]
    assert "METEOR requires the issued metrics" in build["capabilities_failure"]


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
    sdk = compressed("citation-readers.json.gz")[role]
    assert len(sdk) == 6 and sum(map(len, sdk.values())) == 640
    for version, cases in sdk.items():
        expected = {prefix + label + "-" + mode + "-" + kind
                    for prefix in (("sync-", "async-") if version.startswith("python") else ("",))
                    for label in ("direct", "program") for mode in ("json", "legacy", "sse", "lookup")
                    for kind in ("clean", "filename", "wrong_owner", "moved", "truncated", "bad_file_id", "path", "newline")}
        assert set(cases) == expected
        assert all(row["ok"] is key.endswith("-clean") for key, row in cases.items())


def cross(role, peer, builds, old):
    compiled = read(HERE / "cross-build.json")
    for name in (role, "old-" + role):
        parent = name.startswith("old-")
        binary = old[role]["binary"] if parent else builds[role]["engine"]
        linked = (HERE.parent / "serve-storage-guard-release-20261216" if parent else HERE)
        hashes = read(linked / (role + "-linked.json"))["libraries"]
        for driver in compiled[name].values():
            assert driver["engine"] == binary and driver["linked"] == hashes
            assert len(driver["binary"]) == 64
    record = read(HERE / ("cross-" + role + ".json"))
    steps = record["steps"]
    assert [(s["role"], s["mode"]) for s in steps] == [
        ("old-" + role, "start"), (peer, "v1"), (role, "replay"),
        ("old-" + role, "replay"), (role, "start"), ("old-" + peer, "reject"),
        (peer, "v2"), (role, "replay"), (peer, "replay")]
    for index in (0, 4):
        assert steps[index]["prior"] is None
        assert steps[index]["output"] == "pending read n=7 calls=1"
    for index, start, outcome in ((1, 0, "undefined:42"), (6, 4, "function:42")):
        step = steps[index]
        assert step["prior"] == steps[start]["after"] != step["after"]
        assert step["output"] == "pending emitted=0 invalid=400 final=" + outcome + " calls=0"
        for replay in steps[index + 1:index + 3]:
            assert replay["after"] == replay["prior"] == step["after"]
            assert replay["output"] == "complete emitted=0"
    assert steps[5]["prior"] == steps[4]["after"] == steps[5]["after"]
    assert steps[5]["output"] == "400 invalid_program_state emitted=0"
    first, receipt, again = record["evals"]
    assert receipt == again == dict(first, status=200)
    assert first["status"] == 201 and first["count"] == 1 and first["other"] == 409
    assert first["effective"] == [0, 1] and first["half_passed"] is False
    assert ("range" in first["stored"][0]) == (role == "primary")


def main():
    freeze = HERE
    previous = HERE.parent / "serve-storage-guard-release-20261216"
    scope = read(freeze / "native.json")
    old = read(previous / "registration/packages.json")
    issued = read(previous / "issued.json")["publication"]
    builds, device, lease = (read(HERE / (name + ".json")) for name in ("programs", "device", "lease"))
    assert scope["registered_revision"] == issued["publication_revision"] == device["previous"] == 792
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0
    assert lease["nvml_session"]["worker_reaped"] and lease["lease_inherited_by_child"]
    assert device["lease_sha256"] == digest((HERE / "lease.json").read_bytes())
    distribution = read(HERE / "distribution-plan.json")
    assert distribution["source_commit"] == scope["source_commit"]
    assert distribution["publication_revision"] == issued["publication_revision"]
    reviewed = HERE.parent / "serve-rollback-sources-20261217"
    frozen = read(HERE / "freeze.json")
    assert frozen["preflight"] == digest((reviewed / "native-plan.json").read_bytes())
    assert len(frozen["receipts"]) == 93
    assert distribution == dict(read(reviewed / "distribution.json"), require_live_workers=True,
                                live_workers=frozen["workers"])
    changes = set(distribution["roles"]["primary"]["changes"])
    assert len(changes) == 12 and sum(n.startswith("engine/clients/") for n in changes) == 9
    for role, row in distribution["roles"].items():
        assert row["manifest"] == issued[role] and len(row["files"]) == 203
        assert set(row["changes"]) == changes
        for name in changes:
            assert row["files"][name] != row["changes"][name]
    pair = read(HERE / "packages.json")
    transitions = read(HERE / "transitions.json")
    assert transitions["needs_review"] == len(transitions["transitions"]) == 6
    assert transitions["preview_sha256"] == digest(
        (HERE / "preview.json").read_bytes())
    assert transitions["manifests"]["previous"] == {r: issued[r] for r in pair}
    assert transitions["manifests"]["candidate"] == {r: p["manifest_sha256"] for r, p in pair.items()}
    preview = read(HERE / "preview.json")
    assert preview["bindings"] == transitions["bindings"]
    assert len(preview["changes"]) == 62 and len(preview["updated_fallback_inputs"]) == 3
    assert not preview["retained_fallback_inputs"]
    for role, peer in (("primary", "fallback"), ("fallback", "primary")):
        permit = read(HERE / ("migration-" + role + ".json"))
        assert permit["manager"] == digest((ROOT / "tools/serve_recovery/profile_migration.py").read_bytes())
        assert permit["target"] == pair[role]["manifest_sha256"] != permit["peer"] == pair[peer]["manifest_sha256"]
        assert permit["previous"] == issued[role] == pair[role]["parent"]
        refusals = {"explicit_downgrade", "automatic_upgrade", "automatic_downgrade"}
        assert set(permit["verified"]) == refusals | {"explicit_peer_sha256"}
        assert all(permit["verified"][key]["refused"] is True for key in refusals)
        assert len(permit["verified"]["explicit_peer_sha256"]) == len(permit["permit_sha256"]) == 64
        cross(role, peer, builds, old)
        assert len(permit["automatic_peer_sha256"]) == 64 and permit["malformed_refused"]
        assert pair[role]["binary"] == builds[role]["engine"]
        assert pair[role]["ingress_sha256"] == builds[role]["ingress"]
        assert set(pair[role]["service_sources"]) == {
            k.removeprefix("source/") for k in changes if k.startswith("source/")
        } | {"tools/serve_recovery/profile_live_reuse.py"}
        for name, sha in pair[role]["service_sources"].items():
            assert digest((ROOT / name).read_bytes()) == sha
        for name, sha in pair[role]["client_files"].items():
            assert distribution["roles"][role]["files"]["engine/clients/" + name] == sha
        assert pair[role]["client_source"] == distribution["source_commit"]
        support = read(HERE / "support.json")[role]
        assert support["selected_receipt"] == pair[role]["native_build_sha256"]
        assert support["probe_runs"] == 0 and support["inherited_from"] == issued[role]
        assert support["inputs_verified"] == 86
        assert support["original_receipt"] == old[role]["native_build_sha256"]
        assert support["ingress"] == builds[role]["ingress"]
        assert set(support["unchanged"]) == {
            "guardian_sha256", "device_control_sha256", "cuda_probe_sha256"}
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
        for role, version, parent in (("primary", 227, 225), ("fallback", 226, 224)):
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
            assert program["source_inventory"] == frozen["inventory"] and program["inputs"] == frozen["inputs"] == 1156
            assert program["settings_sha256"] == frozen["settings_sha256"]
            assert len(program["selected_options"]) == 33 and program["recompiled"] == 451
            assert program["selected_options"]["Q4T_BUILD_TESTS"] == "OFF" and program["selected_options"]["CMAKE_BUILD_TYPE"] == "Release"
            assert frozen["source_bundle_sha256"] == digest((freeze / (role + "-source.bundle")).read_bytes())
            assert m["container_source"] == digest((ROOT / "src/server/file_video_container.h").read_bytes())
            assert set(preview["changes"]) <= set(frozen["changed_sources"])
            assert len(frozen["changed_sources"]) == 182 and frozen["parent"] == old[role]["native_source"]
            assert m["ingress"] == program["ingress"] != old[role]["ingress_sha256"]
            preflight = program["preflight"]
            assert preflight["candidate_engine"] == program["engine"] == m["engine"] != program["parent_engine"] == old[role]["binary"]
            assert preflight["candidate_protocol"] == program["protocol"] == m["protocol"] == frozen["protocol"]
            assert preflight["registered_protocol"] == old[role]["protocol"]
            assert len(preflight["schemas"]) == 11
            assert {k for k, row in preflight["schemas"].items() if row["changed"]} == {
                "schemas/application.json", "schemas/completion_request.json", "schemas/message.json", "schemas/openapi.json"}
            assert pins["retain_workers"] is True
            assert program["workers"] == m["workers"] == read(previous / "programs.json")[role]["workers"]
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
                assert caps["model_aliases"] == [] and pins["stored_write_receipts"] is True
                earlier = profile_live_reuse.stored_write_sections(caps, reverse=True)
                restored = profile_live_reuse.stored_write_sections(earlier)
                assert all(ledger.canonical(caps[k]) == ledger.canonical(v) for k, v in restored.items())
                assert len(restored) == 4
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
            assert len(set(v["negative_controls"])) == len(v["negative_controls"]) == 2 * (31 + len(sdk))
    assert calls == device["public_requests"] == 52 and generations == device["model_requests"] == 14
    assert device["starts"] == 4
    print("Verified two production binaries, four capacities and 52 public requests, pending programs, Evals and shutdown.")


if __name__ == "__main__":
    main()
