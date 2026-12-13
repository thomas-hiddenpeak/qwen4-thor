"""Reconstruct the two sealed requests and verify the stopped publication."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
ROOT = PHASE.parents[2]
sys.path[:0] = [str(PHASE), str(ROOT)]
from capacity_actor import check_http, READER
from managed_video import original_client
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_video(raw, row):
    actor = original_client()
    fixture = (ROOT / actor.FIXTURE).read_bytes()
    expected = actor.expected_bytes(fixture)
    events = actor.frames(raw["live"].encode())
    replay = actor.frames(raw["replay"].encode())
    stored = json.loads(raw["saved"])
    assert events == replay and len(events) == row["events"]
    assert stored["id"] == row["response"]
    parent, child, annotation = actor.output_ids(events, stored, len(expected))
    assert (parent, child, annotation) == (row["parent"], row["child"], row["annotation"])
    assert raw["live"].splitlines().count(": keep-alive") == row["heartbeats"] >= 2
    assert raw["replay"].splitlines().count(": keep-alive") == row["replay_heartbeats"] == 0
    assert row["elapsed_seconds"] > 120 and len(expected) == row["bytes"] == 1888
    assert sha(expected) == row["output_sha256"] and sha(fixture) == row["source_sha256"]
    assert json.loads(raw["metadata"])["id"] == annotation["file_id"]
    assert json.loads(raw["foreign"])["error"]["code"] == json.loads(raw["absent"])["error"]["code"]
    assert len(row["requests"]) == len(raw) == 9
    for request in row["requests"]:
        name = request["name"]
        wire = raw[name].encode()
        if name.startswith("download"):
            wire = base64.b64decode(wire, validate=True)
            assert wire == expected
        assert sha(wire) == request["sha256"]
        assert request["status"] == (404 if name in ("foreign", "absent") else 200)


def managed():
    result = read(HERE / "managed.json")
    lease = read(HERE / "managed-lease.json")
    roles = read(HERE / "packages.json")
    migrations = read(HERE / "migrations.json")
    plan = read(HERE / "distribution-plan.json")
    reuse = read(HERE / "source-reuse.json")
    frozen = read(PHASE.parent / "serve-distribution-preflight-20261213/distribution-plan.json")
    assert result["status"] == "PASS" and result["physical_revision"] == 776
    assert result["model_starts"] == len(roles) == 2 and result["model_requests"] == 6 and result["http_requests"] == 26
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
            assert set(members["changes"]) == set(frozen["roles"][role]["changes"]) | {"source/tools/serve_recovery/profile_live_reuse.py"}
            assert len(members["changes"]) == 5 and len(members["files"]) == 203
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
            assert sdk["official_python"] == ("2.8.1" if role == "primary" else "2.33.0")
            assert run["metrics"] == metrics and metrics["official_python"] == sdk["official_python"]
            assert run["client_sha256"] == sha(raw(prefix + "client/result.json"))
            assert metrics["sdk_capture_sha256"] == sha(raw(prefix + "client/sdk.json"))
            assert metrics["wire_sha256"] == sha(raw(prefix + "client/http.json.gz"))
            video = item(prefix + "client/video/video.json")
            verify_video(json.loads(gzip.decompress(raw(prefix + "client/video/http.json.gz"))), video)
            assert metrics["video_receipt_sha256"] == sha(raw(prefix + "client/video/video.json"))
            assert metrics["heartbeats"] == video["heartbeats"] and metrics["video_sha256"] == video["output_sha256"]
            assert metrics["model_requests"] == sdk["model_requests"] + video["model_requests"] == 3
            assert metrics["http_requests"] == sdk["requests"] + len(video["requests"]) == 13
            assert all(pkg["client_files"][n] == h for n,h in reuse["client_sources"].items())
        assert len(pids) == 2 and {p for sample in samples for p in sample["pids"]} == pids
        assert not samples[-1]["pids"] and len(samples) == result["strict_samples"]
    matrix = PHASE.parent / "serve-program-tool-contract-20261213/matrix.json"
    assert reuse["client_qualification"] == sha(matrix.read_bytes()) and reuse["client_sources"] == read(matrix)["source"]
    host = PHASE.parent / "serve-host-trigger-removal-20261213"
    assert reuse["host_continuity"] == sha((host / "continuity.json").read_bytes())
    assert reuse["host_device"] == sha((host / "device.json").read_bytes())
    host_manager = "tools/serve_recovery/host_systemd.py"
    for role,pkg in roles.items():
        assert pkg["service_sources"][host_manager] == reuse["host_sources"][host_manager]
    assert len(reuse["python"]) == 4 and len(reuse["node"]) == 2 and not reuse["actual_physical_reboot"]
    print("Verified both sealed project tools, long video requests, keep-alives, replay and tenant isolation.")


def registered():
    record = read(PHASE / "issued.json")
    pub = record["publication"]
    prior = read(PHASE.parent / "serve-integrated-recovery-release-20261213/issued.json")["publication"]
    roles = read(HERE / "packages.json")
    assert record["status"] == "PASS" and pub["desired"] == "STOPPED"
    assert record["previous"] == prior and pub["publication_revision"] == prior["publication_revision"] + 2 == 778
    assert pub["engine"] == roles["primary"]["binary"] and pub["protected_files"] == 13 and pub["model_starts"] == 0
    for role,pkg in roles.items():
        assert pub[role] == pkg["manifest_sha256"] and prior[role] == pkg["parent"]
    lease = read(HERE / "lease.json")
    samples = [json.loads(line) for line in gzip.decompress((HERE / "registration-samples.jsonl.gz").read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease["status"] == "COMPLETED" and lease["child_returncode"] == 0 and lease["nvml_session"]["worker_reaped"]
    assert len(samples) == record["monitored_registration"]["samples"] and not any(row["pids"] for row in samples)
    pr, phase, suite = record["manager_review"], record["source_phase"], record["phase_host_suite"]
    assert pr["state"] == "MERGED" and pr["headRefOid"] == phase["commit"] == roles["primary"]["manager"] and phase["checked"]
    assert suite["total"] == suite["passed"] > 4239 and suite["failed"] == suite["skipped"] == 0
    assert len(record["pending_methods"]) == 12 and record["declared_methods"] == 219
    assert record["day"]["hours_executed"] == 0 and record["day"]["day_owned_by"] == "user"
    assert record["cold"]["checked"] and not record["cold"]["actually_executed"]
    readback = read(HERE / "operator-readback.json")
    assert readback["publication_revision"] == 778 and readback["result"]["source_verified"]
    assert readback["result"]["model_actions"] == 0 and readback["result"]["package"]["manifest_sha256"] == pub["primary"]
    print("Verified rev778 stopped registration, independent rollback and checked operator entry.")


if __name__ == "__main__":
    managed()
    if sys.argv[1:] != ["managed"]:
        registered()
