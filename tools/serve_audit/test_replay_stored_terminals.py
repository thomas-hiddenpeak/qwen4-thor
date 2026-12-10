"""The stored-terminal audit must reject a run that cannot verify SDK exchanges."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class StoredTerminalAuditTest(unittest.TestCase):
    def test_empty_plan_never_creates_a_receipt(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            plan = Path(temporary) / 'plan.json'
            plan.write_text(json.dumps({'sdks': {}}))
            report = Path(temporary) / 'receipt.json'
            for flags, reason in (('-EB', 'all six pinned SDK versions'),
                                  ('-EOB', 'Python assertions enabled')):
                with self.subTest(flags=flags):
                    run = subprocess.run(
                        [sys.executable, flags, '-m', 'tools.serve_audit.replay_stored_terminals',
                         '--sdk-plan', plan, '--native-fixture', plan, '--output', report],
                        cwd=root, capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(reason, run.stderr)
                    self.assertFalse(report.exists())


if __name__ == '__main__':
    unittest.main()
