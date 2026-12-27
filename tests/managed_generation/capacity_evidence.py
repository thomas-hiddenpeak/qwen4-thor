"""Check the four private trial projections and reject corrupt combinations."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from control_kit import run, sha
from tools.serve_ops import contracts
from tools.serve_recovery import profile_contract

REVIEW = ROOT / "docs/evidence/native-admission-20261228"
PAIR = ROOT / "docs/evidence/native-release-pair-20261228"
ROLES = ("primary", "fallback")
CAPS = ("primary", "light")
EXECUTIONS = "34f686946d36fbe37712fad3b83ccaad19a416839b3b0272fd257eab6d7a44fd"


def read(path):
    return json.loads(path.read_bytes())


def pin(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def put(path, data):
    path.write_bytes(json.dumps(data, ensure_ascii=False).encode())


def check_output(result, path, bases, business, pins):
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.stat().st_nlink == 1
    assert result == dict(capacity_evidence_sha256=sha(path), model_actions=False,
                          business_qualified=False, deployment_authorized=False)
    evidence = read(path)
    assert evidence["format"] == "q4t-native-capacity-evidence-v1"
    assert not evidence["business_qualified"] and not evidence["deployment_authorized"]
    assert evidence["images"] == read(PAIR / "host.json")["verification"]["report"]
    assert [evidence[k + "_sha256"] for k in ("baseline", "capacity", "lease")] == pins
    assert evidence["executions_sha256"] == EXECUTIONS
    lease = read(REVIEW / "lease.json")
    summary = {}
    for role, base in zip(ROLES, bases, strict=True):
        previous = read(base / "manifest.json")["recovery_profiles"]
        current = evidence[role]
        assert current["previous_manifest_sha256"] == sha(base / "manifest.json")
        assert current["images_sha256"] == evidence["images"][role]["images_sha256"]
        summary[role] = {}
        for name in CAPS:
            observed = current["profiles"][name]
            row, = [r for r in read(REVIEW / "capacity.json")["rows"]
                    if r["role"] == role and r["profile"] == name]
            assert observed["observations_sha256"] == pin(row)
            assert observed["capacity"] == previous["profiles"][name]
            assert observed["profile"] == name and set(observed) == {
                "profile", "observations_sha256", "capacity", "configuration",
                "capabilities", "startup_memory", "environment"}
            assert current["identity"] == dict(previous["identity"],
                binary_sha256=row["engine"], protocol_sha256=row["protocol"])
            folder = business / role / name
            config = read(folder / "settings.wire")
            assert observed["configuration"] == contracts.configuration(config, version=5)
            assert observed["capabilities"] == read(folder / "capabilities.wire")
            assert observed["startup_memory"] == config["startup_memory"]["checks"]["before_allocations"]
            assert observed["environment"] == dict(
                status="PASS", cleanup_complete=True, env_abort=False, all_queries_ok=True,
                nvml_queries=lease["nvml_session"]["completed_queries"],
                lease_result_sha256=lease["sha256"]["exit.json"])
            # Independent reference computations only. The observations
            # are not the final business record and cannot seal the package.
            check = profile_contract.qualification(
                name, observed["capacity"], current["identity"], observed["capabilities"],
                observed["configuration"], observed["startup_memory"], observed["observations_sha256"])
            assert check["capabilities_sha256"] == current["capabilities_sha256"]
            summary[role][name] = dict(
                projection=pin(observed), configuration=pin(observed["configuration"]),
                capabilities=check["capabilities_sha256"], identity=check["identity_sha256"],
                capacity=check["capacity_sha256"], required=check["startup_required_bytes"])
    return summary


def exercise(tool, images, bases, business, lease, work):
    for command in ([tool], [tool, "prepare-capacity"]):
        help_text = subprocess.run(command, capture_output=True, timeout=5,
                                   env={"PATH": "/nonexistent"})
        assert help_text.returncode == 2 and not help_text.stdout
        assert help_text.stderr.count(b" prepare-capacity BASELINE_SHA ") == 1
    names = ("baseline.json", "capacity.json", "lease.json")
    known = read(REVIEW / "change-validation.json")["artifacts"]
    pins = [known[str((REVIEW / k).relative_to(ROOT))] for k in names]
    assert all(sha(REVIEW / f) == p for f, p in zip(names, pins, strict=True))
    assert sha(business / "executions.json") == EXECUTIONS
    result = work / "evidence.json"
    args = [tool, "prepare-capacity", *pins, REVIEW, *images, *bases, business, lease, EXECUTIONS, result]
    receipt = json.loads(run(*args))
    summary = check_output(receipt, result, bases, business, pins)
    failed = []

    def reject(reason, command):
        run(*command, ok=False)
        assert not os.path.lexists(work / "unexpected.json")
        failed.append(reason)

    reject("existing", args)
    assert sha(result) == receipt["capacity_evidence_sha256"]
    args[-1] = work / "unexpected.json"
    for i in (2, 3, 4, 12):
        cmd = args.copy()
        cmd[i] = "0" * 64
        reject(f"pin-{i}", cmd)
    for i in (6, 8):
        cmd = args.copy()
        cmd[i], cmd[i + 1] = cmd[i + 1], cmd[i]
        reject(f"role-{i}", cmd)
    link = work / "alias"
    link.symlink_to(business, target_is_directory=True)
    reject("symlink-input", args[:10] + [link] + args[11:])
    link.unlink()
    link.symlink_to(result)
    reject("symlink-output", args[:-1] + [link])
    assert link.is_symlink() and sha(result) == receipt["capacity_evidence_sha256"]
    target = work / "sealed"
    target.mkdir(mode=0o700)
    (target / "manifest.json").touch()
    reject("inside-package", args[:-1] + [target / "new.json"])
    assert not (target / "new.json").exists()

    # Recompute fixture pins so negative cases reach the semantic checks.
    # Never write to an actual approval, package, execution or lease.
    review = work / "review"
    review.mkdir()
    for k in names:
        shutil.copyfile(REVIEW / k, review / k)
    capture = work / "captures"
    shutil.copytree(lease, work / "lease")
    for role in ROLES:
        for name in CAPS:
            files = ["settings.wire", "capabilities.wire", "sdk.json",
                     "process-arguments.json", "http.json.gz"]
            if name == "primary":
                files += ["business.json", "delegated.json.gz"]
            dest = capture / role / name
            dest.mkdir(parents=True)
            for k in files:
                shutil.copyfile(business / role / name / k, dest / k)
    shutil.copyfile(business / "executions.json", capture / "executions.json")
    trial = [*args[:5], review, *args[6:10], capture, work / "lease", *args[12:]]
    assert json.loads(run(*trial[:-1], work / "copy.json")) == receipt
    changes = {
        "unequal-lengths": ("sample_offsets_us", [0, 1000000, 2000000]),
        "too-few": ("sample_offsets_us", [0, 1000000, 2000000]),
        "too-fast": ("sample_offsets_us", [0, 999999, 2000000, 3000000]),
        "too-late": ("sample_offsets_us", [0, 1000000, 2000000, 120000000]),
        "threshold": ("threshold", 121319879595),
        "no-streak": ("available", [122000000000, 121319879595, 122000000000, 122000000000]),
        "superfluous": ("available", [122000000000] * 11),
    }
    for reason, (key, value) in changes.items():
        data = read(REVIEW / "capacity.json")
        row = data["rows"][0 if reason == "superfluous" else 1]
        row[key] = value
        if reason == "too-few":
            row["available"] = row["available"][:3]
            assert len(row["available"]) == len(value) == 3
            assert min(row["available"]) >= row["threshold"]
        put(review / "capacity.json", data)
        cmd = trial.copy()
        cmd[3] = sha(review / "capacity.json")
        reject(reason, cmd)
    shutil.copyfile(REVIEW / "capacity.json", review / "capacity.json")
    for reason in ("lease-status", "lease-release", "worker", "exit", "event", "sample", "owner"):
        doc = read(REVIEW / "lease.json")
        if reason == "lease-status":
            doc["status"] = "COMMAND_FAILED"
        elif reason == "lease-release":
            doc["released"] = False
        elif reason == "worker":
            doc["nvml_session"]["worker_reaped"] = False
        else:
            name = {"exit": "exit.json", "event": "events.jsonl"}.get(reason, "nvml-queries.jsonl")
            src = work / "lease" / name
            rows = ([read(lease / name)] if reason == "exit" else
                    [json.loads(line) for line in (lease / name).read_bytes().splitlines()])
            if reason == "exit":
                rows[0]["child_returncode"] = 1
            elif reason == "event":
                rows.pop()
            elif reason == "owner":
                next(r for r in rows if r["pids"])["pids"] = [1]
            else:
                rows[0]["status"] = "TIMEOUT"
            src.write_text("".join(json.dumps(r) + "\n" for r in rows))
            doc["sha256"][name] = sha(src)
        put(review / "lease.json", doc)
        cmd = trial.copy()
        cmd[4] = sha(review / "lease.json")
        reject(reason, cmd)
        if reason in {"exit", "event", "sample", "owner"}:
            shutil.copyfile(lease / name, src)
    shutil.copyfile(REVIEW / "lease.json", review / "lease.json")
    for reason in ("owner-id", "exit-code", "pending", "live", "overshoot", "duplicate",
                   "foreign", "terminal", "actor", "shell", "missing", "budget", "mtp",
                   "drift", "startup", "config", "alias", "late-ready", "soft-limit"):
        doc = read(REVIEW / "capacity.json")
        row = doc["rows"][0]
        runs = read(business / "executions.json")
        entry = runs["primary"]["primary"]
        folder = capture / "primary/primary"
        original = business / "primary/primary"
        if reason == "owner-id":
            entry["pid"] = 1
        elif reason == "exit-code":
            entry["model_exit"] = row["model_exit"] = 2
        elif reason in ("pending", "live", "overshoot"):
            key = {"pending": "pending_bytes", "live": "live_bytes", "overshoot": "peak_bytes"}[reason]
            entry["quota"][key] = row["quota"][key] = entry["quota"]["limit_bytes"] + 1
        elif reason == "duplicate":
            doc["rows"][2] = row
        elif reason == "missing":
            runs["fallback"].pop("light")
        elif reason == "actor":
            row["delegated"]["foreign"] = entry["delegated"]["foreign"] = 200
        elif reason == "shell":
            detail = read(original / "business.json")
            detail["requests"][-1]["status"] = row["shell"]["program-foreign"] = 200
            put(folder / "business.json", detail)
            entry["shell_sha256"] = row["shell_sha256"] = sha(folder / "business.json")
        elif reason in ("terminal", "foreign"):
            detail = read(original / "sdk.json")
            if reason == "terminal":
                detail["final_event"] = row["sdk"]["final_event"] = "response.failed"
            else:
                detail["foreign_status"] = row["sdk"]["foreign_status"] = 200
            put(folder / "sdk.json", detail)
            entry["customer_sha256"] = row["customer_sha256"] = sha(folder / "sdk.json")
        elif reason == "drift":
            detail = read(original / "capabilities.wire")
            detail["uploads"]["md5"] = "optional_system_libcrypto_request_local"
            put(folder / "capabilities.wire", detail)
            entry["capabilities"] = row["capabilities"] = sha(folder / "capabilities.wire")
        else:
            cfg = read(original / "settings.wire")
            checks = cfg["startup_memory"]["checks"]
            if reason == "budget":
                cfg["max_context_tokens"]["effective"] -= 1
            elif reason == "mtp":
                cfg["runtime"]["mtp_enabled"] = False
            elif reason == "startup":
                checks["before_allocations"]["observed_available_bytes"] = 1
            elif reason == "config":
                cfg["listeners"]["operations"]["host"] = "0.0.0.0"
            elif reason == "alias":
                cfg["model_aliases"] = ["test"]
            elif reason == "late-ready":
                checks["before_ready"]["observed_available_bytes"] = 1
            else:
                cfg["startup_memory"]["hard_limit"] = True
            row["memory"] = cfg["startup_memory"]
            entry["before_allocations"] = checks["before_allocations"]
            put(folder / "settings.wire", cfg)
            entry["configuration"] = row["configuration"] = sha(folder / "settings.wire")
        put(review / "capacity.json", doc)
        put(capture / "executions.json", runs)
        cmd = trial.copy()
        cmd[3] = sha(review / "capacity.json")
        cmd[12] = sha(capture / "executions.json")
        reject(reason, cmd)
        for file in ("business.json", "settings.wire", "sdk.json", "capabilities.wire"):
            shutil.copyfile(original / file, folder / file)
    assert len(set(failed)) == len(failed)
    assert sha(result) == receipt["capacity_evidence_sha256"]
    return dict(tool=sha(tool), runs=summary, receipt=receipt, rejected=failed)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 9:
        raise SystemExit("TOOL PRIMARY_IMAGES FALLBACK_IMAGES PRIMARY_BASE FALLBACK_BASE BUSINESS LEASE OUTPUT")
    os.umask(0o077)
    exe, primary, fallback, before, reserve, captures, nvml, output = map(Path, sys.argv[1:])
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        report = exercise(exe, [primary, fallback], [before, reserve], captures, nvml, Path(directory))
    with output.open("x") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    print("Four capacity projections verified,", len(report["rejected"]), "invalid inputs refused")
