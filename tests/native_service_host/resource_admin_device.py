"""Explicit administrator test on disposable cgroup-v2 domains. No GPU work."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import ledger, resource_install as old, resource_kernel as kernel
from tools.serve_recovery import store, test_resource_install


class RoundTrip(test_resource_install.InstallationFixture):
    def setUp(self):
        super().setUp()
        self.set_directory(self.directory)
        self.addCleanup(self.remember)

    def set_directory(self, directory):
        self.directory = directory
        self.records = self.directory/'admin'
        self.private = self.records/old.PRIVATE
        self.public = self.directory/old.PUBLIC

    def remember(self):
        # The existing fixture also handles interrupted setup before ready.
        if self.private.exists():
            value = old.load(self.directory)
            self.assertEqual(value['service_id'], self.sid)
            self.roots.add(kernel.CGROUP/('q4t-resource-'+value['domain_id']))

    def call(self, op, *, fail=False, sid=None, change=None, unprivileged=False):
        args = [str(BINARY), op, '--directory', str(self.directory),
                '--service-id', sid or self.sid]
        if op == 'init':
            options = {'runtime-uid': self.uid, 'runtime-gid': self.gid,
                       'memory-high-mib': 32, 'memory-max-mib': 64, 'tasks-max': 32}
            options.update(change or {})
            for key, value in options.items():
                args.extend(['--'+key, str(value)])
        identity = (dict(user=self.uid, group=self.gid, extra_groups=[])
                    if unprivileged else {})
        p = subprocess.run(args, env={'PATH': '/nonexistent'}, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=5, **identity)
        if fail:
            self.assertEqual(p.returncode, 1)
            self.assertFalse(p.stdout)
            self.assertTrue(p.stderr.startswith(b'Resource operation failed.'))
            return
        self.assertEqual(p.returncode, 0, p.stderr[-200:])
        self.assertFalse(p.stderr)
        return json.loads(p.stdout)

    def remove(self):
        result = self.call('remove')
        self.assertTrue(result['removed'] and result['history_retained'])
        self.assertEqual(result, old.remove(self.directory))
        self.assertFalse(Path(result['record']['root']).exists())
        self.assertEqual(old.load(self.directory)['phase'], 'removed')

    def test_native_to_legacy_and_back(self):
        self.call('init', fail=True, unprivileged=True)
        for bad in [{'memory-high-mib': 31}, {'memory-max-mib': 31},
                    {'tasks-max': 4097}, {'runtime-uid': 0}, {'runtime-gid': 0}]:
            self.call('init', change=bad, fail=True)
        self.assertFalse(self.directory.exists())
        created = self.call('init')
        self.assertEqual(created, self.initialize())
        self.assertEqual(created, self.call('init'))
        self.assertEqual(self.call('status'), old.status(self.directory))
        self.assertEqual(created, self.call('renew'))
        before = self.private.read_bytes()
        self.call('init', change={'tasks-max': 33}, fail=True)
        self.call('status', sid=str(uuid.uuid4()), fail=True)
        self.assertEqual(self.private.read_bytes(), before)
        self.remove()
        self.call('init', fail=True)
        self.assertEqual(self.call('status'), old.status(self.directory))

    def test_legacy_to_native_with_lost_publication(self):
        first = self.initialize()
        self.public.unlink()
        before = self.private.read_bytes()
        self.assertEqual(self.call('init-resume'), first)
        self.assertEqual(old.read_public(self.directory), first)
        self.assertEqual(self.private.read_bytes(), before)
        self.remove()

    def test_no_reconstruction_or_ambiguous_authority(self):
        self.initialize()
        self.remember()
        before = self.public.read_bytes()
        saved = self.private.rename(self.private.with_name('saved'))
        try:
            self.call('init', fail=True)
            self.call('init-resume', fail=True)
            self.assertFalse(self.private.exists())
            self.assertEqual(self.public.read_bytes(), before)
        finally:
            saved.rename(self.private)
        with old.exclusive(self.directory):
            self.call('remove', fail=True)
        for name in ('device-association.json', 'device-association-bound.json',
                     'device-association.json.published.pending'):
            marker = self.records/name
            marker.touch(mode=0o600)
            try:
                self.call('remove', fail=True)
                self.call('init-resume', fail=True)
                self.assertEqual(self.public.read_bytes(), before)
            finally:
                marker.unlink()
        self.remove()

    def test_active_removal_does_not_signal(self):
        self.call('init')
        process, _ = self.run_worker('join')
        self.call('remove', fail=True)
        self.assertIsNone(process.poll())
        self.assertEqual(old.load(self.directory)['phase'], 'revoking')
        self.assertFalse(json.loads(self.public.read_bytes())['admission_enabled'])
        self.call('init-resume', fail=True)
        process.terminate()
        process.wait(timeout=2)
        self.remove()

    def test_interrupted_kernel_creation(self):
        original = kernel.write

        def interrupt(fd, name, amount):
            original(fd, name, amount)
            if name == 'memory.high':
                raise OSError('test after first leaf limit')
        with mock.patch.object(kernel, 'write', interrupt), self.assertRaises(OSError):
            self.initialize()
        root = next(iter(self.roots))
        identity = kernel.identity(root)
        self.assertEqual(old.load(self.directory)['phase'], 'prepared')
        restored = self.call('init-resume')
        self.assertEqual(restored['record']['root_identity'], identity)
        self.assertEqual(old.finish(self.directory), restored)
        self.remove()

    def denied_path(self, directory):
        self.set_directory(directory)
        self.directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.call('init', fail=True)
        finally:
            self.remember()
        self.assertFalse(self.directory.exists())
        self.assertFalse(self.roots)

    def test_oversized_escaped_binding(self):
        path = self.parent.joinpath(*(['é'*120]*12))/'installation'
        self.assertLess(len(os.fsencode(path)), 4096)
        self.assertGreater(len(json.dumps(str(path))), 8192)
        self.denied_path(path)

    def test_invalid_path_encoding(self):
        self.denied_path(self.parent/os.fsdecode(b'bad-\xc3'))

    def test_non_ascii_directory(self):
        self.set_directory(self.parent/'资源组')
        self.assertEqual(self.call('init'), self.initialize())
        self.remove()

    def test_empty_bootstrap_prefix(self):
        self.directory.mkdir(mode=0o755)
        self.directory.chmod(0o755)
        unrelated = self.directory/'existing'
        unrelated.touch()
        self.call('init', fail=True)
        self.assertFalse(self.records.exists())
        unrelated.unlink()
        self.call('init-resume', fail=True)
        self.assertTrue(self.call('init')['admission_enabled'])
        self.remove()

    def test_interruption_before_opening_private_temporary(self):
        self.records.mkdir(mode=0o700, parents=True)
        self.directory.chmod(0o755)
        (self.records/'admin.lock').touch(mode=0o600)
        self.call('init-resume', fail=True)
        self.assertTrue(self.call('init')['admission_enabled'])
        self.remove()

    def test_private_write_interruption(self):
        def partial(fd, raw):
            os.write(fd, raw[:len(raw)//2])
            raise OSError('test partial first write')
        with mock.patch.object(store.Store, 'write_all', partial), self.assertRaises(OSError):
            self.initialize()
        self.assertFalse(self.public.exists())
        self.assertFalse(self.private.exists())
        self.assertTrue(self.call('init')['admission_enabled'])
        self.remove()

    def test_revocation_budget(self):
        self.initialize()
        initial = old.load(self.directory)
        root = Path(initial['record']['root'])
        for phase, remaining in [('ready', 3), ('revoking', 2), ('empty', 1)]:
            old.commit(self.directory, dict(initial, phase=phase,
                                            revision=2**63-remaining))
            before = self.private.read_bytes(), self.public.read_bytes()
            self.call('remove', fail=True)
            self.assertEqual(before, (self.private.read_bytes(), self.public.read_bytes()))
            self.assertTrue(all((root/leaf).is_dir() for leaf in kernel.NAMES))
        old.commit(self.directory, dict(initial, revision=2**63-4))
        self.remove()
        self.assertEqual(old.load(self.directory)['revision'], 2**63-1)

    def test_removal_checkpoint_and_substitution(self):
        first = self.initialize()
        root = Path(first['record']['root'])
        original = Path.rmdir

        def interrupt(path):
            original(path)
            if path == root/'outer':
                raise OSError('test after first empty removal')
        with mock.patch.object(Path, 'rmdir', interrupt), self.assertRaises(OSError):
            old.remove(self.directory)
        self.assertEqual(old.load(self.directory)['phase'], 'empty')
        (root/'outer').mkdir()
        self.call('remove', fail=True)
        self.assertTrue((root/'outer').is_dir() and (root/'service').is_dir())
        (root/'outer').rmdir()
        self.remove()

    def test_simulated_boot_renewal(self):
        self.initialize()
        value = old.load(self.directory)
        with kernel.Scope(value['record']) as scope:
            self.assertTrue(scope.empty('outer') and scope.empty())
        root = Path(value['record']['root'])
        for role in kernel.NAMES:
            (root/role).rmdir()
        root.rmdir()
        self.call('renew', fail=True)
        self.assertFalse(root.exists())
        # The host is not rebooted. Only this removed fixture has a
        # synthetic previous boot identity.
        value['record']['boot_id'] = str(uuid.uuid4())
        old.commit(self.directory, dict(value, revision=2**63-2))
        checkpoint = self.private.read_bytes()
        self.call('renew', fail=True)
        self.assertEqual(self.private.read_bytes(), checkpoint)
        self.assertFalse(root.exists())
        old.commit(self.directory, value)
        self.assertEqual(self.call('status'), old.status(self.directory))
        root.mkdir()
        self.call('renew', fail=True)
        root.rmdir()
        answer = self.call('renew')
        self.assertEqual(old.renew(self.directory), answer)
        self.assertEqual(self.call('renew'), answer)
        after = old.load(self.directory)
        self.assertEqual(after['previous_record'], value['record'])
        self.assertEqual(after['revision'], value['revision']+2)
        self.remove()

    def test_recover_renewal_after_checkpoint(self):
        self.initialize()
        value = old.load(self.directory)
        original = deepcopy(value['record'])
        value['record']['boot_id'] = str(uuid.uuid4())
        value.update(phase='renewing', revision=value['revision']+1,
                     renewal=dict(target_boot=original['boot_id'],
                                  source_sha256=ledger.digest(value['record'])))
        old.commit(self.directory, value)
        self.assertEqual(self.call('init-resume')['record'], original)
        self.assertEqual(old.load(self.directory)['previous_record'], value['record'])
        self.remove()


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) < 2:
        raise SystemExit('Provide the trusted q4t-resource-control binary')
    BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main(verbosity=2)
