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
sys.path[:0] = [str(PHASE.parent / "serve-reader-provider-release-20261215"), str(ROOT)]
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
    frozen = read(PHASE / "freeze.json")
    assert result["status"] == "PASS" and result["physical_revision"] == 786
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
            members = plan["roles"][role]
            assert frozen["distribution"] == receipt["distribution"]["plan_sha256"]
            assert len(members["changes"]) == 9 and len(members["files"]) == 203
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
            assert len(permit["automatic_peer_sha256"]) == len(permit["automatic_reverse_sha256"]) == 64
            peer = "fallback" if role == "primary" else "primary"
            assert permit["peer"] == roles[peer]["manifest_sha256"]
            assert permit["same_role_registry_and_policy"] and permit["upgrade_and_revert_without_grant"]
            assert permit["automatic_peer_sha256"] == migrations[peer]["automatic_reverse_sha256"]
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
    assert len(reuse["client_sources"]) == 2 and len(reuse["service_sources"]) == 7
    assert len(reuse["source_receipts"]) == 13 and not reuse["changed_schema_files"]
    assert result["lease_sha256"] == sha((HERE / "managed-lease.json").read_bytes())
    assert lease == read(PHASE / "device.json")
    for group in ("client_sources", "service_sources", "source_receipts"):
        for path, digest in reuse[group].items():
            assert sha((ROOT / path).read_bytes()) == digest, path
    original = PHASE.parent / "serve-reader-provider-release-20261215"
    previous = read(original / "issued.json")
    old = read(original / "registration/packages.json")
    assert sha((original / "issued.json").read_bytes()) == frozen["prior_issuance"]
    assert previous["publication"]["publication_revision"] == frozen["registered_revision"] == 786
    guardian = read(PHASE.parent / "serve-host-runtime-admission-20261215/guardian.json")
    assert guardian["candidate"] == frozen["guardian"] and len(guardian["inputs"]) == 20
    surface = read(HERE / "method-surface.json")
    assert surface["remaining"] == previous["pending_methods"] and len(surface["remaining"]) == 12
    for role, pkg in roles.items():
        prior = old[role]
        retained = read(PHASE / ("reuse-" + role + ".json"))
        assert prior["manifest_sha256"] == retained["previous"] == pkg["parent"]
        assert pkg["manifest_sha256"] == retained["sealed"] != pkg["parent"]
        assert pkg["client_source"] == pkg["manager"] == frozen["source_commit"]
        assert retained["guardian"] == frozen["guardian"] and retained["model_starts"] == 0
        assert retained["same_workers"] and retained["same_assets"] and retained["same_registry"]
        assert retained["capacity"] == prior["profile_sha256"] == pkg["profile_sha256"]
        for key in ("binary", "native_source", "protocol", "shell", "ingress_sha256", "openapi_sha256",
                    "capacity_qualification", "source_http", "profile_sha256", "model_assets"):
            assert pkg[key] == prior[key]
        assert pkg["model_assets"] == 223 and pkg["source_files"] == 170
        accepted = original / (role + "-verification.json")
        assert sha(accepted.read_bytes()) == pkg["capacity_qualification"] == retained["prior_qualification"]
        assert read(accepted)["status"] == "PASS" and read(accepted)["profile_hashes"] == retained["capacity"]
        assert pkg["binary"] == retained["binary"] and pkg["ingress_sha256"] == retained["ingress"]
        assert old[role]["native_build_sha256"] != pkg["native_build_sha256"]
        assert pkg["service_sources"] == reuse["service_sources"]
        assert sorted(plan["roles"][role]["changes"]) == retained["changed_members"]
        assert plan["roles"][role]["manifest"] == prior["manifest_sha256"]
        assert surface["roles"][role]["manifest"] == pkg["manifest_sha256"]
        assert surface["roles"][role]["exact_success"] == 219 and surface["roles"][role]["required"] == 231
        for path, digest in reuse["service_sources"].items():
            assert plan["roles"][role]["files"]["source/" + path] == digest
        for path, digest in reuse["client_sources"].items():
            assert plan["roles"][role]["files"]["engine/clients/" + path] == pkg["client_files"][path] == digest
    assert len({pkg["binary"] for pkg in roles.values()}) == 2
    assert migrations == {k: read(PHASE / ("migration-" + k + ".json")) for k in roles}
    transitions = read(HERE / "task-preflight.json")
    assert transitions["preview_sha256"] == sha((PHASE.parent / "serve-rev786-handoff-20261215/preview.json").read_bytes())
    assert transitions["needs_review"] == 0 and len(transitions["transitions"]) == 6
    assert transitions["bindings"]["candidate"] == transitions["bindings"]["previous"]
    assert transitions["manifests"]["candidate"] == {k: v["manifest_sha256"] for k, v in roles.items()}
    for item in transitions["transitions"]:
        same = item["source"].split("/")[1] == item["target"].split("/")[1]
        assert item["status"] == ("unchanged" if same else "reviewed")
        if not same:
            assert sha((ROOT / item["evidence"]).read_bytes()) == item["archive_sha256"]
    import runpy
    from tools.ci import release_conditions
    report = release_conditions.match(read(HERE / "queue-before.json"), previous, HERE)
    assert report == read(HERE / "condition-match.json") and len(report["groups"]) == 2
    runpy.run_path(str(HERE / "host_copy.py"))["verify"](read(HERE / "host-copy.json"))
    readers = runpy.run_path(str(HERE / "readers.py"))
    readers["verify"](read(HERE / "readers.json"), read(readers["STANDALONE"] / "qualified.json"))
    replay = runpy.run_path(str(HERE / "project_stream_matrix.py"))
    replay["check"](read(HERE / "project-stream-sdks.json"))
    print("Verified sealed pair, capacity reuse, both live tool sessions, SDK controls and cross-tenant rejection.")


if __name__ == "__main__":
    assert sys.argv[1:] in ([], ["managed"])
    managed()
