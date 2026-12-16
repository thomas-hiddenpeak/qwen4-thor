"""Keep collector evidence and release only a unit test's own temporary data."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.project_tasks import store, test_tasks


def task():
    return test_tasks.Tasks("test_complete_then_duplicate_is_read_only")


class FixtureLifetime(unittest.TestCase):
    def setUp(self):
        work = store.ROOT / ".q4t-work"
        work.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        redirected = patch.multiple(test_tasks, BASE=self.root, UNIT_BASE=self.root)
        redirected.start()
        self.addCleanup(redirected.stop)

    def test_repeated_setup_keeps_unrelated_sibling(self):
        case = task()
        self.addCleanup(case.doCleanups)
        case.setUp()
        first = case.directory
        sentinel = first.parent / "unrelated"
        sentinel.write_text("keep")
        case.setUp()
        second = case.directory
        self.assertNotEqual(first, second)
        self.assertTrue(case.doCleanups())
        self.assertEqual(list(sentinel.parent.iterdir()), [sentinel])

    def test_outer_case_owns_manually_created_tasks(self):
        owner = unittest.TestCase()
        self.addCleanup(owner.doCleanups)
        first, second = task(), task()
        first.setUp(owner=owner)
        second.setUp(owner=owner)
        self.assertTrue(first.directory.exists() and second.directory.exists())
        self.assertTrue(owner.doCleanups())
        self.assertFalse(first.directory.exists() or second.directory.exists())

    def test_failed_setup_cleans_directory_and_restores_umask(self):
        case = task()
        self.addCleanup(os.umask, os.umask(0o027))
        self.addCleanup(case.doCleanups)
        with patch.object(store, "init", side_effect=OSError("setup failed")):
            with self.assertRaisesRegex(OSError, "setup failed"):
                case.setUp()
        self.assertTrue(case.doCleanups())
        self.assertFalse(case.directory.exists())
        self.assertEqual(os.umask(0o027), 0o027)

    def test_evidence_collector_can_read_after_suite(self):
        with patch.object(test_tasks, "BASE", self.root / "stage"):
            case = task()
            self.addCleanup(case.doCleanups)
            case.setUp()
            path = case.directory / "commands.json"
            store.write_new(path, b"[]")
            self.assertTrue(case.doCleanups())
            self.assertEqual(path.read_bytes(), b"[]")
