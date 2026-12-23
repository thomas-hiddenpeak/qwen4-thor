"""Verify the exact media programs a capacity profile will execute."""
import os
from pathlib import Path
import tempfile
import unittest

from tools.serve_live.package_workers import stage_profile
from tools.serve_service import package


class ProfileWorkers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root/'build'
        self.source.mkdir()
        for name in ('q4t', *package.LIVE_WORKERS):
            path = self.source/name
            path.write_bytes(b'\x7fELF' + name.encode())
            path.chmod(0o700)
        self.engine = self.source/'q4t'
        self.digest = package.sha(self.engine)
        self.qualified = dict(profile='q4t-live-workers-v1', engine_sha256=self.digest,
                              files={n: package.sha(self.source/n) for n in package.LIVE_WORKERS})
        self.destination = self.root/'engine'

    def stage(self):
        return stage_profile(self.destination, self.engine, self.digest, self.source, self.qualified)

    def test_stages_all_reviewed_binaries_as_private_copies(self):
        link = self.root/'selected-q4t'
        link.symlink_to(self.engine)
        self.engine = link
        self.assertEqual(self.stage(), self.destination/'q4t')
        self.assertEqual({p.name for p in self.destination.iterdir()}, {'q4t', *package.LIVE_WORKERS})
        for path in self.destination.iterdir():
            original = self.source/path.name
            self.assertEqual(package.sha(path), package.sha(original))
            self.assertEqual(path.stat().st_mode & 0o777, 0o500)
            self.assertFalse(path.samefile(original))

    def test_foreign_engine_selection_is_rejected(self):
        self.qualified['engine_sha256'] = '0'*64
        with self.assertRaisesRegex(RuntimeError, 'this engine'):
            self.stage()
        self.assertFalse(self.destination.exists())

    def test_changed_engine_is_rejected(self):
        self.engine.write_bytes(b'\x7fELFchanged')
        with self.assertRaisesRegex(RuntimeError, 'engine identity'):
            self.stage()
        self.assertFalse(self.destination.exists())

    def test_changed_last_worker_leaves_nothing_and_can_be_retried(self):
        path = self.source/package.LIVE_WORKERS[-1]
        previous = path.read_bytes()
        path.write_bytes(previous + b'changed')
        with self.assertRaisesRegex(RuntimeError, 'identity differs'):
            self.stage()
        self.assertEqual(list(self.root.iterdir()), [self.source])
        path.write_bytes(previous)
        self.assertTrue(self.stage().is_file())

    def test_all_three_worker_identities_are_required(self):
        self.qualified['files'].pop(package.LIVE_WORKERS[1])
        with self.assertRaisesRegex(RuntimeError, 'inventory'):
            self.stage()
        self.assertFalse(self.destination.exists())

    def test_missing_symlink_or_nonexecutable_worker_is_rejected(self):
        path = self.source/package.LIVE_WORKERS[1]
        backup = path.rename(self.root/'original')
        with self.assertRaises(FileNotFoundError):
            self.stage()
        path.symlink_to(backup)
        with self.assertRaises(OSError):
            self.stage()
        path.unlink()
        backup.rename(path)
        path.chmod(0o400)
        with self.assertRaisesRegex(RuntimeError, 'invalid media executable'):
            self.stage()
        self.assertFalse(self.destination.exists())

    def test_existing_output_is_preserved(self):
        self.stage()
        inodes = {p.name: os.stat(p).st_ino for p in self.destination.iterdir()}
        with self.assertRaisesRegex(RuntimeError, 'fresh profile'):
            self.stage()
        self.assertEqual(inodes, {p.name: os.stat(p).st_ino for p in self.destination.iterdir()})

    def test_nonexecutable_engine_is_rejected(self):
        self.engine.chmod(0o400)
        with self.assertRaisesRegex(RuntimeError, 'engine executable'):
            self.stage()
        self.assertFalse(self.destination.exists())
