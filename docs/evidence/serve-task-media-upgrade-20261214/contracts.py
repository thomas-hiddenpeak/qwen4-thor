"""Exercise the two directed reviews and the source-only upgrade on native storage."""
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


def check():
    os.umask(0o077)
    rows = json.loads((ROOT / protocol.REGISTRY).read_bytes())["releases"]
    approved = [r for r in rows if r["evidence"] == str((HERE / "records.tar.gz").relative_to(ROOT))]
    assert len(approved) == 2
    records = {}
    for row in approved:
        names = [k for k in dir(previous.Protocol) if k.startswith((
            'test_directed_registry', 'test_saved_tool_wire', 'test_unknown_request',
            'test_saved_approval', 'test_terminal_results', 'test_target_service',
            'test_format_digest', 'test_plan_review', 'test_sigkill_active'))]
        assert len(names) == 9
        tests = unittest.TestSuite(previous.Protocol(name) for name in names)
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
    index, = [i for i, v in enumerate(versions) if v['release'].startswith('pr534-main-')]
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
        runtime = Path(temp) / 'old'
        migration_fixtures.extract_runtime(index, runtime)
        prior = json.loads(subprocess.check_output([sys.executable, "-IB", helper, "--old-writer", runtime]))
        assert prior["runtime"] == versions[index]["runtime_sources"]
        upgrade = history.verify_anchor(runtime, prior)
        return dict(tests=records, upgrade=upgrade, source_sha256=store.digest(prior["runtime"]))


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
