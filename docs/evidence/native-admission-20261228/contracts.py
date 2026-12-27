"""Verify six exact Chat task transitions and their common prior SQLite writer."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.project_tasks import migration, migration_fixtures, protocol, store
from tools.project_tasks import test_protocol as previous


def reject(before, after, code="protocol_unsupported"):
    try:
        protocol.reviewed(before, after)
    except store.ContractError as error:
        assert error.code == code
        return
    raise AssertionError("Unexpected grant for a different binding or direction")


def check(prefix):
    os.umask(0o077)
    rows = json.loads((ROOT / protocol.REGISTRY).read_bytes())["releases"]
    approved = [r for r in rows if r["evidence"] == str((HERE / "records.tar.gz").relative_to(ROOT))]
    assert len(approved) == 6
    records = {}
    for row in approved:
        names = [k for k in dir(previous.Protocol) if k.startswith((
            'test_existing_eight_migrations', 'test_saved_tool_wire', 'test_unknown_request',
            'test_saved_approval', 'test_terminal_results', 'test_target_service',
            'test_format_digest', 'test_plan_review', 'test_sigkill_active'))]
        assert len(names) == 9
        tests = unittest.TestSuite(previous.Protocol(name) for name in names)
        # Each transition has its own grant, even when both directions are approved.
        before = dict(model=row["model"], template_sha256=row["template_sha256"],
                      protocol_sha256=row["from_protocol_sha256"])
        after = dict(before, protocol_sha256=row["to_protocol_sha256"])
        assert protocol.reviewed(before, after) == row
        alternate = [v for v in approved if v["from_protocol_sha256"] == after["protocol_sha256"]
                     and v["to_protocol_sha256"] == before["protocol_sha256"]]
        if alternate:
            assert protocol.reviewed(after, before) == alternate[0]
            assert row["release"] != alternate[0]["release"]
        else:
            reject(after, before)
        reject(before, dict(after, protocol_sha256="f" * 64))
        reject(dict(before, model="alias"), dict(after, model="alias"))
        reject(dict(before, template_sha256="e" * 64), dict(after, template_sha256="e" * 64))
        for field in ("client_id", "base_url", "connect_host", "key_sha256", "ca_sha256"):
            reject(dict(before, **{field: "same"}), dict(after, **{field: "other"}), "binding_changed")
        with tempfile.TemporaryDirectory(dir=ROOT / "build") as tmp:
            registry = Path(tmp) / "single.json"
            registry.write_text(json.dumps(dict(format="q4t.project.task.protocols.v1", releases=[row])))
            with patch.object(protocol, "REGISTRY", registry):
                assert protocol.reviewed(before, after) == row
                reject(after, before)
                registry.write_text(json.dumps(dict(format="q4t.project.task.protocols.v1", releases=[row, row])))
                reject(before, after)
        log = io.StringIO()
        with patch.multiple(previous, REVIEW=row, BEFORE=row["from_protocol_sha256"],
                            AFTER=row["to_protocol_sha256"]):
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(tests)
        if not result.wasSuccessful():
            raise RuntimeError(log.getvalue())
        assert result.testsRun == len(names) and not result.skipped
        records[row["release"]] = log.getvalue()
    helper = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    spec = importlib.util.spec_from_file_location("history", helper)
    history = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(history)
    versions = json.loads((ROOT / migration.REGISTRY).read_bytes())["releases"]
    index, = [i for i, v in enumerate(versions) if v['release'].startswith(prefix)]
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
        runtime = Path(temp) / 'old'
        migration_fixtures.extract_runtime(index, runtime)
        prior = json.loads(subprocess.check_output([sys.executable, "-IB", helper, "--old-writer", runtime]))
        assert prior["runtime"] == versions[index]["runtime_sources"]
        upgrade = history.verify_anchor(runtime, prior)
        return dict(tests=records, upgrade=upgrade, source_sha256=store.digest(prior["runtime"]),
                    registered_edges=len(approved), independent_reverse_grants=2,
                    unregistered_reverse_denied=True, ambiguous_rejected=True)


if __name__ == "__main__":
    print(json.dumps({key: check("pr1655-" + key + "-") for key in ("main", "before")}, indent=2))
