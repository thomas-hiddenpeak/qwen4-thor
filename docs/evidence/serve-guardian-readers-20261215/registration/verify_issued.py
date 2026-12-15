"""Reconcile the stopped rev788 handoff with the measured leases and both sealed packages."""
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PHASE = HERE.parent
ROOT = PHASE.parents[2]
sys.path[:0] = [str(PHASE), str(ROOT)]
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(path):
    return json.loads(path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_steps(steps, record):
    """Check archival and public CLI replies without touching live service state."""
    pub = record["publication"]
    elapsed = record["delivery_timing"]["registration"]
    assert elapsed == steps["lease"]
    rows = steps["markers"]
    expected = ["maintenance/before.stdout"]
    expected.extend("maintenance/" + name + "-apply.stdout" for name in ("generations", "versions", "intents"))
    expected.extend(["maintenance/after.stdout", "maintenance/result.json",
                     "publication/capacity-rechecked.json", "publication/plan.json"])
    expected.extend("publication/" + k + ".bound.stdout" for k in (
        "publish", "version-prepare", "version-register", "status", "check", "publish-status", "version-status"))
    expected.append("publication/result.json")
    assert [r["file"] for r in rows] == expected
    dt = datetime.fromisoformat
    start, end = dt(elapsed["start"]), dt(elapsed["end"])
    assert abs((end - start).total_seconds() - elapsed["seconds"]) < 1
    last = start
    for row in rows:
        time = dt(row["modified_at"])
        assert last <= time <= end and row["interval_seconds"] == round((time - last).total_seconds(), 3)
        assert len(bytes.fromhex(row["sha256"])) == 32
        last = time
    assert steps["after_last_marker_seconds"] == round((end - last).total_seconds(), 3)
    names = {"generations": "generations", "versions": "cycles", "intents": "requests"}
    assert steps["archived"].keys() == steps["pools"].keys() == names.keys()
    for name, member in names.items():
        limit = steps["pools"][name]
        entry = steps["archived"][name]
        retirement = record["maintenance"]["pools"][name]
        assert entry["status"] == "RETIRED" and entry["current_unchanged"] is True
        assert entry["deleted_files"] == 0 and entry["model_actions"] is False
        assert entry["version_policy_unchanged" if name == "versions" else "packages_unchanged"] is True
        assert entry[member] == retirement["archived"] and entry["plan_sha256"] == retirement["sha256"]
        assert limit["before"] == limit["capacity"] == limit["after"] + 1 == retirement["before"]
    replies = steps["installed"]
    assert all(r["automatic_start"] is False and r["model_actions"] is False for r in replies.values())
    service, check = replies["status"], replies["check"]
    assert service["state"] == service["desired"] == check["desired"] == "STOPPED"
    assert service["cleanup_confirmed"] is True and not service["business_ready"] and not service["live_control"]
    assert check["package_verified"] and check["state_checked"] and check["client_state_valid"]
    assert check["status"] == "PASS" and not check["gpu_queries"]
    active, registry = replies["publish-status"], replies["version-status"]
    assert active["ready"] and active["status"] == "PASS" and active["revision"] == pub["publication_revision"]
    assert active["phase"] == "stable" and registry["revision"] == pub["version_revision"]
    assert registry["enabled"] and not registry["pending"] and not registry["live_control"]
    assert registry["last_fault"] is None and registry["selected"] == registry["launch_payload"] == "primary"
    assert registry["root_manifest_sha256"] == registry["payload_manifest_sha256"] == pub["primary"]


def original_qualification(record):
    # Do not replace the earlier inventory with a newer checkout's file.
    replay = read(HERE / "qualification-replay.json")
    anchor = next(r for r in record["parallel_source_work"] if r["pr"] == 658)
    change = next(r for r in record["parallel_source_work"] if r["pr"] == 662)
    assert replay["qualified"] == anchor["merge"] and replay["handoff"] == change["merge"]
    assert replay["model_starts"] == 0
    assert replay["reply"][-1] == "Reviewed source, independent rollback, Guardian inputs and operator checks verified."
    policy = read(PHASE.parent / "serve-host-policy-handoff-20261215/change-validation.json")
    phase = read(PHASE / "change-validation.json")
    assert replay["original_verifier"] == phase["verify"]
    for label, receipt in (("phase", phase), ("policy", policy)):
        for key in ("inputs", "artifacts"):
            assert replay[label + "_" + key] == len(receipt[key])
    name = "tools/serve_audit/inventory.json"
    assert replay["inventory_old"] == policy["inputs"][name]
    soak = read(PHASE.parent / "serve-soak-stop-audit-20261215/change-validation.json")
    assert replay["inventory_new"] == soak["inputs"][name]
    assert replay["inventory_new"] != replay["inventory_old"]
    assert (HERE / "current-tree-refusal.log").read_text().strip() == "AssertionError: " + name
    updated = replay["inventory_updates"]
    assert set(updated) == {"tools/serve_soak/native_report.py", "tools/serve_soak/native_observations.py"}
    for path, value in updated.items():
        assert value["after"] == soak["inputs"][path] != value["before"]


def registered():
    record = read(PHASE / "issued.json")
    original_qualification(record)
    pub = record["publication"]
    prior = read(PHASE.parent / "serve-reader-provider-release-20261215/issued.json")["publication"]
    roles = read(HERE / "packages.json")
    assert record["status"] == "PASS" and pub["desired"] == "STOPPED"
    assert record["previous"] == prior and pub["publication_revision"] == prior["publication_revision"] + 2 == 788
    assert pub["engine"] == roles["primary"]["binary"] and pub["protected_files"] == 13 and pub["model_starts"] == 0
    for role,pkg in roles.items():
        assert pub[role] == pkg["manifest_sha256"] and prior[role] == pkg["parent"]
    transitions = read(HERE / "installed-task-transitions.json")
    review = record["project_task_review"]
    assert transitions == read(HERE / "task-preflight.json")
    assert review == read(HERE / "task-review.json")
    assert review["verified_reuse"] and review["model_starts"] == review["reads"] == 0
    expected = read(HERE / "condition-match.json")
    assert read(HERE / "installed-conditions.json") == dict(expected, issued_revision=788)
    assert pub["profile_budget_preserved"] and pub["engine"] == prior["engine"]
    assert pub["version_revision"] == prior["version_revision"] + 1
    assert pub["status"] == "PASS" and pub["previous_profile_revision"] == prior["profile_revision"]
    # When both registry and policy are identical the profile manager
    # does not write a migration. The version registry still advances.
    steps = read(HERE / "registration-intervals.json")
    verify_steps(steps, record)
    ident = steps["profile_identity"]
    assert pub["profile_revision"] == pub["previous_profile_revision"] == ident["revision"]
    assert ident["pending"] is None and ident["selected"] == "primary"
    assert ident["roles"].keys() == roles.keys()
    for values in ident["roles"].values():
        for key in ("registries", "policy"):
            before, after = values[key]
            assert before == after and len(bytes.fromhex(before)) == 32
    assert ident["installed_registry"] == ident["roles"]["primary"]["registries"][0]
    assert ident["installed_registry"] != ident["roles"]["fallback"]["registries"][0]
    assert sha((HERE / "installed_resource_probe.py").read_bytes()) == read(HERE / "installed-resource.json")["probe_sha256"]
    assert sha((HERE / "lease.json").read_bytes()) == record["monitored_registration"]["lease_sha256"]
    assert record["controller_and_clients"]["guardian_sha256"] == read(PHASE / "freeze.json")["guardian"]
    assert record["controller_and_clients"]["sdk_matrix_sha256"] == sha((HERE / "readers.json").read_bytes())
    assert record["controller_and_clients"]["host_receipt_sha256"] == sha((HERE / "host-copy.json").read_bytes())
    qualification = record["qualification"]
    assert qualification["capacity_starts"] == qualification["capacity_http_requests"] == 0
    assert qualification["capacity_generations"] == 0 and qualification["capacity_profiles_reused"] == 4
    assert qualification["capacity_comparison_sha256"] == sha((ROOT / "docs" / qualification["capacity_comparison"]).read_bytes())
    assert qualification["managed_sha256"] == sha((HERE / "managed.json").read_bytes())
    assert qualification["packages_sha256"] == sha((HERE / "packages.json").read_bytes())
    assert (qualification["managed_starts"], qualification["managed_generations"],
            qualification["managed_http_requests"]) == (2, 4, 8)
    maintenance = record["maintenance"]
    assert maintenance["status"] == "PASS" and maintenance["model_starts"] == 0
    assert set(maintenance["pools"]) == {"versions", "generations", "intents"}
    for kind, action in maintenance["pools"].items():
        plan = record["retention_plans"]["reused"][kind]
        assert action["unchanged_bytes_and_inodes"] and action["archived"] == [plan["selected"]]
        assert action["sha256"] == plan["plan_sha256"]
    assert record["retention_plans"]["physical_revision"] == 786
    assert not record["retention_plans"]["files_moved"]
    assert record["source_checkout"] == sha((HERE / "operator-sources.json").read_bytes())
    parallel = read(HERE / "parallel-source-work.json")
    assert record["parallel_source_work"] == parallel
    levels = {row["pr"]: row["level"] for row in parallel}
    assert len(levels) == len(parallel)
    assert levels == {658: 2, 659: 1, 660: 1, 661: 1, 662: 1}
    assert all(row["affected_contracts"] == "SUCCESS" for row in parallel)
    for label, row in (("previous", prior), ("candidate", pub)):
        assert transitions["manifests"][label] == {name: row[name] for name in roles}
    assert transitions["needs_review"] == 0 and len(transitions["transitions"]) == 6
    resource = read(HERE / "installed-resource.json")
    assert resource["issued"]["prepared"] and resource["empty_domain_removed"] and resource["unchanged_run_directory"]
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
    assert lease["lease_inherited_by_child"] and record["monitored_registration"]["model_starts"] == 0
    assert samples and len(samples) == record["monitored_registration"]["samples"] and not any(row["pids"] for row in samples)
    pr, phase, suite = record["manager_review"], record["source_phase"], record["phase_host_suite"]
    assert pr["state"] == "MERGED" and pr["mergeCommit"]["oid"] == phase["commit"] == roles["primary"]["manager"] and phase["checked"]
    assert suite["total"] == suite["passed"] == 4363 and suite["failed"] == suite["skipped"] == 0
    surface = read(HERE / "method-surface.json")
    assert len(record["pending_methods"]) == 12 and record["declared_methods"] == 219
    assert record["required_methods"] == 231 and record["pending_methods"] == surface["remaining"]
    assert surface["exact_success_count"] == record["declared_methods"]
    assert record["verified_material_count"] == 186
    dt = datetime.fromisoformat
    job = dt(suite["job_started"]), dt(suite["job_completed"])
    assert (job[1] - job[0]).total_seconds() == suite["job_seconds"]
    timings = record["delivery_timing"]
    assert timings["ci"]["headSha"] == phase["commit"] and timings["ci"]["conclusion"] == "success"
    assert job[0] < dt(timings["managed"]["start"]) < dt(timings["managed"]["end"]) < job[1]
    assert job[1] <= dt(timings["registration"]["start"])
    assert abs(timings["managed_ci_overlap_seconds"] - timings["managed"]["seconds"]) < 1
    matches = review["matched"]
    assert len(matches) == 6 and review["need_review"] == review["new_grants"] == 0
    assert sum(m["status"] == "unchanged" for m in matches) == 2
    assert sum(m["status"] == "reviewed" for m in matches) == 4
    assert record["day"]["hours_executed"] == 0 and record["day"]["day_owned_by"] == "user"
    assert record["cold"]["checked"] and not record["cold"]["actually_executed"]
    assert record["distribution"]["changed_per_role"] == 9
    assert record["distribution"]["plan_sha256"] == sha((HERE / "distribution-plan.json").read_bytes())
    assert record["inherited_sdk_and_host_sources"] == sha((HERE / "source-reuse.json").read_bytes())
    operator = read(HERE / "operator-sources.json")
    assert all(item["plan"] == record[key]["plan_sha256"] for key, item in operator["entries"].items())
    assert record["cold"]["model_actions"] == 0
    assert not record["cold"]["host_filter_installed"] and not record["cold"]["host_units_modified"]
    readback = read(HERE / "operator-readback.json")
    assert readback["publication_revision"] == 788 and readback["result"]["source_verified"]
    assert readback["result"]["model_actions"] == 0 and readback["result"]["package"]["manifest_sha256"] == pub["primary"]
    assert readback["storage_ready"] and readback["available_bytes"] >= readback["minimum_bytes"]
    assert readback["minimum_bytes"] == record["day"]["minimum_evidence_free_bytes"]
    assert readback["operator_sha256"] == record["day"]["operator_sha256"]
    assert record["cold"]["limits"] == dict(starts=1, chats=3, probes=1,
                                             controls=2000, seconds=600)
    print("Verified rev788 stopped registration, independent rollback and checked operator entry.")


if __name__ == "__main__":
    registered()
