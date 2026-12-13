"""Exercise exact historical writers and the ordinary source upgrade on private stores."""
import argparse
from hashlib import sha256
import json
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STATES = {"completed": "COMPLETED", "tool_result": "TOOLS_PENDING",
          "wire": "REQUEST_UNKNOWN", "tool_returned": "TOOL_UNKNOWN"}
KEYS = ("state", "outcome", "answer", "requests", "tool_attempts", "saved_tool_results",
        "remaining_requests", "remaining_tools", "automatic_retry")


def labels():
    from tools.project_tasks import engine
    directory = HERE.parent / "serve-chat-storage-prefix-20261109/business-01"
    files = ["json.wire", "json-retrieve.wire", "unretained.wire", "stream-stored.wire", "stream.wire"]
    result, expected = {}, []
    for name in files:
        raw = (directory / name).read_bytes()
        stream = name == "stream.wire"
        if stream:
            value = engine.chat.read_sse(io.BytesIO(raw))
            actual = None
        else:
            actual = json.loads(raw)["metadata"]
            value = engine.chat.read_json(io.BytesIO(raw))
        assert value.metadata == actual
        count = len(value.choices) if isinstance(value, engine.chat.MultiCompletion) else 1
        if count > 1:
            assert all(value.select(i).metadata == actual for i in range(count))
        expected.append([value.id, not stream, actual, count])
        result[name] = dict(sha256=sha256(raw).hexdigest(), metadata=actual, choices=count)
    assert result["json.wire"] == result["json-retrieve.wire"] and result["json.wire"]["metadata"] == {"stage": "json"}
    assert result["unretained.wire"]["metadata"] == {"stage": "response-only"}
    assert result["stream-stored.wire"]["metadata"] == {"stage": "stream"}
    node = subprocess.check_output(["node", HERE / "labels.mjs", *(directory / name for name in files)])
    assert json.loads(node) == expected
    return result


def projection(status):
    return {key: status[key] for key in KEYS}


def old_writer(source):
    # Project source comes from the archive, the shared transport double from the
    # test suite. Verify this distinction before allowing the writer to start.
    sys.path[:0] = [str(source), str(ROOT), str(ROOT / "tools/examples")]
    from tools.project_tasks import engine, migration, runner, store, test_tasks
    assert store.ROOT == source and all(Path(module.__file__).is_relative_to(source)
                                       for module in (engine, engine.chat, migration, runner))
    root = source / "build/tasks"
    root.parent.mkdir(mode=0o700)
    store.init(root)
    project = source / "build/project"
    (project / "docs").mkdir(parents=True)
    shutil.copyfile(ROOT / "docs/MODEL.md", project / "docs/MODEL.md")
    binding = test_tasks.BINDING
    outputs = {}
    for key, phase in STATES.items():
        name = store.task_name(binding["client_id"], key)
        spec = engine.specification(binding, "Read the opening of docs/MODEL.md", stream=False)
        store.create(root, name, spec)
        def boundary(kind, *_):
            if kind == key:
                raise InterruptedError(key)
        with store.open_task(root, name) as ledger:
            try:
                engine.run(ledger, binding, test_tasks.FakeClient(path="docs/MODEL.md"),
                           records=test_tasks.CountedRecords(project), checkpoint=boundary)
            except InterruptedError as error:
                assert str(error) == key and key != "completed"
        status = runner.inspect(root, binding, key)
        assert status["state"] == phase
        outputs[key] = projection(status)
    print(json.dumps(dict(states=outputs, runtime=engine.sources())))


def verify_anchor(source, previous):
    from tools.project_tasks import backup, engine, migration, runner, store, test_tasks
    root = source / "build/tasks"
    binding = test_tasks.BINDING
    reads = source / "build/project/executions.jsonl"
    before = reads.read_bytes()
    snapshots = {}
    for wire in root.glob("tasks/*/*.bin"):
        snapshots[wire] = sha256(wire.read_bytes()).hexdigest()
    # The supported prior version must be usable by both the backup and migration paths.
    snap = backup.snapshot(root, root.parent / "snapshot")
    assert snap["no_execution"]
    backup.verify(Path(snap["snapshot"]), snap["snapshot_sha256"])
    results = {}
    for key, phase in STATES.items():
        try:
            runner.inspect(root, binding, key)
        except store.ContractError as error:
            assert error.code == "runtime_changed"
        else:
            raise AssertionError("current sources accepted an unmigrated task")
        path = root.parent / (key + "-plan.json")
        proposal = migration.prepare(root, binding, key, path, "Verify the recorded source upgrade")
        assert proposal["no_execution"] and json.loads(path.read_bytes())["source_spec"]["runtime_sources"] == previous["runtime"]
        accepted = migration.apply(root, binding, key, path, proposal["plan_sha256"])
        again = migration.apply(root, binding, key, path, proposal["plan_sha256"])
        assert accepted["no_execution"] and accepted["migration_applied"] and again["already_applied"]
        assert again["revision"] == accepted["revision"]
        state = runner.inspect(root, binding, key)
        assert projection(state) == previous["states"][key] and state["migrations"] == 1
        results[key] = dict(before=phase, after=state["state"], requests=state["requests"],
                            saved_tool_results=state["saved_tool_results"])
    assert reads.read_bytes() == before and all(sha256(w.read_bytes()).hexdigest() == h for w, h in snapshots.items())
    for key in ("wire", "tool_returned", "completed"):
        client = test_tasks.FakeClient(fail=True)
        status = runner.resume(root, binding, key, client)
        assert status["state"] == STATES[key] and not client.calls and client.cap_calls == 0
    # Only the explicitly resumed, known-result task can issue its remaining request.
    client = test_tasks.FakeClient(path="docs/MODEL.md")
    status = runner.resume(root, binding, "tool_result", client, records=test_tasks.CountedRecords(reads.parent))
    assert len(client.calls) == 1 and status["state"] == "COMPLETED" and status["saved_tool_results"] == 1
    assert status["answer"] == previous["states"]["completed"]["answer"] and "[docs/MODEL.md:L1-L3]" in status["answer"]
    assert reads.read_bytes() == before
    altered = dict(previous["runtime"])
    altered["tools/project_tasks/engine.py"] = "0" * 64
    try:
        migration.supported(dict(runtime_sources=altered, budget_profile=engine.budget.PROFILE), engine.sources())
    except store.ContractError as error:
        assert error.code == "runtime_unsupported"
    else:
        raise AssertionError("unreviewed source was accepted")
    return dict(tasks=results, verified_snapshot=True, repeated_tool_reads=0,
                explicit_known_result_model_calls=len(client.calls), altered_source="runtime_unsupported")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-writer", type=Path)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.old_writer:
        old_writer(args.old_writer)
        return
    sys.path.insert(0, str(ROOT))
    from tools.project_tasks import migration, migration_fixtures, store
    rows = json.loads((ROOT / migration.REGISTRY).read_bytes())["releases"]
    results = {}
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as directory:
        for i, row in enumerate(rows):
            if row["evidence"] != str((HERE / "source-history.tar.gz").relative_to(ROOT)):
                continue
            source = Path(directory) / row["release"]
            migration_fixtures.extract_runtime(i, source)
            previous = json.loads(subprocess.check_output([sys.executable, "-IB", __file__, "--old-writer", source]))
            assert previous["runtime"] == row["runtime_sources"]
            results[row["release"]] = dict(source_commit=row["source_commit"],
                source_map_sha256=store.digest(previous["runtime"]), **verify_anchor(source, previous))
    assert len(results) == 4
    results = dict(upgrades=results, chat_metadata=labels())
    if args.write:
        args.write.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    else:
        assert results == json.loads((HERE / "upgrade.json").read_bytes())
    print("PASS: four exact source upgrades, sixteen tasks, four snapshots, no repeated tool reads")


if __name__ == "__main__":
    main()
