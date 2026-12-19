"""Refresh the release and operator handoffs using a verified local publication and its receipt."""
from pathlib import Path
import hashlib
import json
import os
import re


def verify_registration(build, pub, *, stopped_handoff=False):
    state = build / "service-native-state"

    def policy(name):
        source = state / name / "policy.json"
        return json.loads(source.read_bytes())["state"]["policy"]

    published = policy("service-publication")
    versions = policy("version-selection")
    payloads = versions["registry"]["payloads"]
    if (published["phase"] != "stable" or
            published["revision"] != pub["publication_revision"] or
            published["current"]["manifest_sha256"] != pub["primary"] or
            any(payloads[role]["manifest_sha256"] != pub[role]
                for role in ("primary", "fallback"))):
        raise ValueError("Receipt differs from the installed registration")
    if stopped_handoff:
        verify_stopped_handoff(build, pub, published["current"], versions)


def verify_stopped_handoff(build, pub, current, versions):
    """Recheck the live selection and intent before describing a stopped deployment."""
    state = build / "service-native-state"
    ledger = state / "ledger.json"
    profile = state / "profile-selection/policy.json"
    service = state / "service.json"
    # A historical manifest-only handoff has neither selection revisions nor
    # native state. Omitted fields must never opt a native installation out.
    if ("version_revision" not in pub and "profile_revision" not in pub and
            "revision" not in versions and "package" not in current and
            not any(os.path.lexists(p) for p in (ledger, profile, service))):
        return
    try:
        descriptor = json.loads(service.read_bytes())
        capacity = json.loads(profile.read_bytes())["state"]["policy"]
        for head, key in ((versions, "version_revision"), (capacity, "profile_revision")):
            if (type(head["revision"]) is not int or type(pub[key]) is not int or
                    head["revision"] != pub[key]):
                raise ValueError("Stale handoff revision for " + key)
        if (versions["registry"]["root_manifest_sha256"] != pub["primary"] or
                versions["selected"] != "primary" or versions["switch"] is not None or
                versions["terminal_fault"] is not None or capacity["pending"] is not None):
            raise ValueError("Unsettled version or capacity selection")
        if (descriptor["manifest_sha256"] != pub["primary"] or
                descriptor["package"] != current["package"] or
                str((build / "service").resolve(strict=True)) != current["package"] or
                current["engine_binary_sha256"] != pub["engine"]):
            raise ValueError("Installed service descriptor differs from the handoff")
        for name, key in (("q4t.release.json", "engine_release_sha256"),
                          ("service.release.json", "service_release_sha256")):
            with (build / name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != current[key]:
                    raise ValueError("Installed release file changed: " + name)
        live = json.loads(ledger.read_bytes())["state"]
        if (live["service_id"] != descriptor["service_id"] or live["desired"] != "STOPPED" or
                live["active"] != {"model": None, "controller": None, "gateway": None}):
            raise ValueError("The installed service has not finished stopping")
    except (OSError, KeyError, TypeError) as exc:
        raise ValueError("Incomplete stopped service handoff") from exc


def checked_plan(info):
    path = Path(info["plan"])
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != info["plan_sha256"]:
        raise ValueError("Operator plan digest differs from the receipt")
    plan = json.loads(data)
    if Path(plan["output"]) != path.parent:
        raise ValueError("Operator plan names a different output directory")
    return path, plan


def refresh_delivery_task(task, publication, ref):
    revision = publication["publication_revision"]
    previous = task.get("latest_release", {})
    if (isinstance(previous, dict) and type(previous.get("revision")) is int and
            previous["revision"] < revision):
        task.setdefault(f"release_revision_{previous['revision']}", previous)
    task["latest_release"] = dict(
        revision=revision, state=publication["desired"],
        primary_manifest_sha256=publication["primary"],
        fallback_manifest_sha256=publication["fallback"],
        binary_sha256=publication["engine"],
        new_gpu_starts=publication["model_starts"], evidence=ref)
    if re.fullmatch(r"rev[0-9]+_delivered_remaining_deliveries", task.get("state", "")):
        task["state"] = f"rev{revision}_delivered_remaining_deliveries"


def refresh_queue(matrix, record, ref, receipt_path, day):
    queue = matrix.get("execution_queue")
    if queue is None:
        return
    publication = record["publication"]
    revision = publication["publication_revision"]
    same_revision = queue.get("registered_baseline") == revision
    queue.update(registered_baseline=revision, registration=ref)
    installed = {role: publication.get(role) for role in ("primary", "fallback")}
    for condition in queue.get("conditional_deployment_blockers", []):
        if "observed_packages" in condition:
            matches = (condition["observed_packages"] == installed and
                       all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)
                           for v in installed.values()))
            # A refresh neither installs a source fix nor resolves a pending review.
            status = condition.get("package_status")
            # Older observations were keyed by the two manifests alone.
            by_revision = ("source_condition_version" in queue or
                           status == "source_qualified_not_in_registered_pair")
            if (not matches or (by_revision and
                                condition.get("observed_on_revision") != revision)):
                condition["package_status"] = "requires_package_review"
            elif status is None and not by_revision:
                condition["package_status"] = "observed_on_installed_pair"
    if day or not same_revision:
        queue["handoff"] = day["receipt"] if day else ref
    if "bounded_next" in queue:
        queue["bounded_next"]["registered_revision"] = revision
    if "current_group" in queue:
        queue["current_group"]["last_issued"] = ref
    upcoming = queue.get("next_integrated_release", {})
    if upcoming.get("state") == "not_scheduled":
        upcoming["registered_parent"] = revision

    # The operator's product source and the phase CI commit can differ.
    phase = record.get("source_phase", {})
    product = record.get("day", {}).get("source") if day else None
    for field, value in (("registered_source_commit", product),
                         ("phase_qualification_commit", phase.get("commit") if phase.get("checked") is True else None)):
        if isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value):
            queue[field] = value
        elif not same_revision:
            queue.pop(field, None)
    comparison = Path("registration/source-reuse.json")
    if product and (receipt_path.parent / comparison).is_file():
        queue["registered_source_comparison"] = (Path(ref).parent / comparison).as_posix()
    elif not same_revision:
        queue.pop("registered_source_comparison", None)

    previous = queue.get("current_soak_operator", {})
    hours = previous.get("hours_run", 0)
    if hours and previous.get("publication_revision") != revision:
        history = queue.setdefault("executed_soak_history", [])
        if previous not in history:
            history.append(previous)
    if day:
        if previous.get("publication_revision") == revision and hours > day["hours_run"]:
            raise ValueError("Queue records more operator hours than the verified task handoff")
        queue["current_soak_operator"] = dict(publication_revision=revision, receipt=day["receipt"],
            plan_sha256=day["plan_sha256"], owned_by=day["owner"], hours_run=day["hours_run"],
            navigation="DELIVERY_QUEUE_2026-12-12.md#当前设备的长稳入口")
    elif previous.get("publication_revision") != revision:
        queue["current_soak_operator"] = dict(publication_revision=revision, receipt=ref,
                                              state="awaiting_verified_plan", owned_by="user")


def day_readiness(day):
    """Older day receipts were issued only after a successful full preflight."""
    checked = day.get("checked", "disk_preflight" not in day)
    if type(checked) is not bool:
        raise ValueError("Invalid day preflight result")
    if "disk_preflight" not in day:
        return {"checked": checked}
    space = day["disk_preflight"]
    if not isinstance(space, dict) or type(space.get("ready")) is not bool:
        raise ValueError("Invalid day disk preflight")
    required = space.get("required_free_bytes")
    if (type(required) is not int or required <= 0
            or required != day["minimum_evidence_free_bytes"]
            or (checked and not space["ready"])):
        raise ValueError("Day readiness conflicts with its disk requirement")
    if "observed_free_bytes" in space:
        free = space["observed_free_bytes"]
        if type(free) is not int or free < 0 or (free >= required) != space["ready"]:
            raise ValueError("Day disk preflight conflicts with observed free space")
    return {"checked": checked, "disk_preflight": space}


def refresh_operator_tasks(matrix, record, ref, installed, readiness):
    rows = {task["id"]: task for task in matrix["tasks"]}
    pub = record["publication"]
    revision = pub["publication_revision"]
    day, cold = record["day"], record["cold"]
    day_path, soak = checked_plan(day)
    cold_path, preflight = checked_plan(cold)
    if (soak["package"] != preflight["package"] or
            soak["package"]["manifest_sha256"] != pub["primary"] or
            Path(soak["package"]["package"]).resolve() != installed.resolve() or
            preflight["source_commit"] != soak["source_commit"] or
            soak["source_commit"] != day["source"]):
        raise ValueError("Operator plans do not refer to the issued package and source")
    operator = Path(day["operator"])
    if (operator.parent != day_path.parent or not os.access(operator, os.X_OK) or
            hashlib.sha256(operator.read_bytes()).hexdigest() != day["operator_sha256"]):
        raise ValueError("Operator entry differs from its checked identity")
    handoff_bytes = (day_path.parent / "handoff.json").read_bytes()
    handoff = json.loads(handoff_bytes)
    if (handoff["plan"] != str(day_path) or handoff["user_runs_day"] is not True or
            handoff["automatically_started"] is not False or
            soak["profile"] != "day" or soak["day_run_owner"] != "user" or
            len(soak["audio_cycles"]) != day["audio_pairs"] or day["hours_executed"] != 0 or
            cold["model_actions"] != 0 or cold["host_units_modified"] is not False or
            preflight["host_root_filter_installed"] is not False or
            preflight["other_services_modified"] is not False):
        raise ValueError("Receipt does not describe operator-owned, prepared plans")
    manifests = [Path(entry["path"]) for entry in soak["protected"]
                 if Path(entry["path"]).parts[-3:] == ("build", "service", "manifest.json")
                 and entry["sha256"] == pub["primary"]]
    if len(manifests) != 1 or manifests[0].resolve() != (installed / "manifest.json").resolve():
        raise ValueError("Checked operator workspace does not use the installed package")
    native = {key: day[key] for key in ("audio_pairs", "first_hour_business", "business_requests",
                                        "plan", "plan_sha256", "operator", "operator_sha256",
                                        "checked_at", "minimum_evidence_free_bytes", "hours_executed")}
    native.update(revision=revision, workspace=str(manifests[0].parents[2]),
                  package=soak["package"], source_commit=soak["source_commit"],
                  handoff_sha256=hashlib.sha256(handoff_bytes).hexdigest(),
                  source_files=len(soak["sources"]), **readiness)
    # A preparation receipt can refresh entry points, never erase recorded runs.
    def publish(task, field, current, observed):
        previous = rows[task].get(field, {})
        if previous.get(observed):
            if previous["revision"] == revision:
                if previous.get("plan_sha256") != current["plan_sha256"]:
                    raise ValueError("Completed run refers to another plan")
                return
            history = rows[task].setdefault("executed_operator_handoffs", [])
            if previous not in history:
                history.append(previous)
        rows[task][field] = current

    publish("Q03", "current_native_day_handoff", native, "hours_executed")
    publish("Q03", "current_day_handoff", dict(
        revision=revision, receipt=ref, plan_sha256=day["plan_sha256"],
        hours_run=day["hours_executed"], owner="user", prepared=True, **readiness), "hours_run")
    publish("R07", "current_cold_preflight", dict(
        revision=revision, receipt=ref, plan=str(cold_path), plan_sha256=cold["plan_sha256"],
        model_starts=0, executed=False), "executed")
    rows["R07"]["current_execution_prerequisite"] = (
        "Use the plan for the currently issued package. Check current device owners "
        "at execution time before inducing a genuine cold NVML failure.")


def refresh(root, deployment, receipt_path):
    status = root / "docs/STATUS.md"
    record = json.loads(receipt_path.read_bytes())
    pub = record["publication"]
    issued_stages = ("issued", "device_issued_handoffs_prepared",
                     "stopped_default_and_operator_handoff")
    if (record["stage"] not in issued_stages or pub["status"] != "PASS" or
            pub["desired"] != "STOPPED" or pub["model_starts"] != 0 or
            not pub["profile_budget_preserved"] or not pub["protected_files"] or
            pub["primary"] == pub["fallback"]):
        raise ValueError("Incomplete stopped issuance")
    for key in ("primary", "fallback", "engine"):
        if not re.fullmatch("[0-9a-f]{64}", pub[key]):
            raise ValueError("Invalid release identity")
    state = deployment / "build"
    for name, key in (("service/manifest.json", "primary"), ("q4t", "engine")):
        with (state / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != pub[key]:
                raise ValueError("Installed identity changed")
    required = record["required_methods"]
    declared = record["declared_methods"]
    if (type(required) is not int or type(declared) is not int or
            not 0 <= declared <= required or required == 0):
        raise ValueError("Invalid method coverage")
    revision = pub["publication_revision"]
    ref = receipt_path.relative_to(root / "docs").as_posix()
    day = record.get("day", {})
    operator = record["stage"] == "stopped_default_and_operator_handoff" or "operator" in day
    readiness = day_readiness(day) if operator else None
    soak = "真实 24 小时运行由用户安排。"
    if readiness and not readiness["checked"]:
        space = readiness.get("disk_preflight")
        if space and not space["ready"] and "observed_free_bytes" in space:
            soak = (f"长稳磁盘预检可用 {space['observed_free_bytes']:,} 字节，"
                    f"低于要求的 {space['required_free_bytes']:,} 字节。" + soak)
        else:
            soak = "长稳预检待通过。" + soak
    text = status.read_text()
    start = text.index("## 当前实际默认\n")
    end = text.index("## 全部任务进展与剩余缺口\n", start)
    summary = f"""## 当前实际默认

本机已登记 **默认 rev{revision}**。登记时服务意图为 `STOPPED`，模型启动 {pub['model_starts']} 次，{pub['protected_files']} 份客户与恢复状态通过复核。[rev{revision} 发行回执]({ref})

| 已登记产物 | SHA-256 |
|---|---|
| 主服务包清单 | `{pub['primary']}` |
| 回退服务包清单 | `{pub['fallback']}` |
| 默认引擎 | `{pub['engine']}` |

发行包为范围内 {required} 个方法中的 {declared} 个声明了预期成功状态。各方法的实际业务验收、剩余媒体后端、客户端与恢复组合见[逐项任务表](serve-master-goals-v2.json)。{soak}

"""
    # Existing Realtime and Live clients consume the first such phrase.
    # Never publish a summary shadowed by a historical record.
    if re.search(r"默认\s*rev[0-9]+", text[:start]):
        raise ValueError("Historical release shadows the current STATUS handoff")
    text = text[:start] + summary + text[end:]
    row = "| Q02/Q03 | 已登记的发行和回退包见上表。Q03 记录对应的长稳计划和运行状态。 |"
    text, count = re.subn(r"^\| Q02/Q03 \|[^\n]+\|$", lambda _: row, text, flags=re.M)
    if count != 1:
        raise ValueError("Expected one delivery handoff row")
    matrix_path = root / "docs/serve-master-goals-v2.json"
    updated = None
    if matrix_path.exists():
        matrix = json.loads(matrix_path.read_bytes())
        delivery = next((task for task in matrix["tasks"] if task["id"] == "Q02"), None)
        if operator:
            refresh_operator_tasks(matrix, record, ref, state / "service", readiness)
        if delivery is not None:
            refresh_delivery_task(delivery, pub, ref)
        if operator or delivery is not None:
            day_handoff = None
            if operator:
                day_handoff = next(task["current_day_handoff"] for task in matrix["tasks"] if task["id"] == "Q03")
            refresh_queue(matrix, record, ref, receipt_path, day_handoff)
            updated = json.dumps(matrix, ensure_ascii=False, indent=2) + "\n"
    verify_registration(state, pub, stopped_handoff=True)
    if updated is not None:
        matrix_path.write_text(updated)
    status.write_text(text)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--deployment", required=True, type=Path)
    parser.add_argument("--receipt", required=True, type=Path)
    args = parser.parse_args()
    refresh(args.checkout.resolve(), args.deployment.resolve(), args.receipt.resolve())
