"""Run as a trusted administrator on disposable CPU domains. No model startup."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import ledger, resource_install as old, resource_kernel as kernel
from tools.serve_recovery import test_resource_install


class Entry(test_resource_install.InstallationFixture):
    def setUp(self):
        super().setUp()
        self.selected = kernel.policy(192, 256, 48)
        self.public = self.initialize()
        self.pin = ledger.digest(dict(directory=str(self.directory), publication=self.public))
        self.work = self.parent/'work'
        self.work.mkdir(mode=0o700)
        self.lease = self.work/'lease'
        self.lease.touch()
        for path in [self.work, self.lease]:
            os.chown(path, self.uid, self.gid)
        self.state = self.work/'test'
        model = self.parent/'model'
        (model/'ple').mkdir(parents=True)
        for path in [model, model/'ple']:
            path.chmod(0o755)
        for name in ('config.json', 'tokenizer.json', 'tokenizer_config.json',
                     'test.safetensors', 'ple/test.bin'):
            (model/name).write_bytes(b'{}')
            (model/name).chmod(0o644)
        self.init = ['init', '--state', str(self.state), '--model-dir', str(model),
                     '--lease', str(self.lease), '--port', '20312']
        self.pins = ['--resource-directory', str(self.directory), '--service-id',
                     self.sid, '--resource-binding-sha256', self.pin]
        self.entry = [str(ENTER), 'check', '--directory', str(self.directory),
                      '--service-id', self.sid, '--binding-sha256', self.pin,
                      '--state', str(self.state)]
        self.user = dict(user=self.uid, group=self.gid, extra_groups=[])

    def run_args(self, args, *, denied=False, user=False, extra=None, pass_fds=()):
        p = subprocess.run(args, capture_output=True, timeout=9, env=dict(
            {'PATH': '/nonexistent'}, **(extra or {})), pass_fds=pass_fds,
            stdin=subprocess.DEVNULL, **(self.user if user else {}))
        if denied:
            self.assertEqual(p.returncode, 1, p.stderr[-240:])
            self.assertFalse(p.stdout)
            return p.stderr
        self.assertEqual(p.returncode, 0, p.stderr[-240:])
        return json.loads(p.stdout)

    def cli(self, args, **kw):
        return self.run_args([str(ENGINE), 'service', *args], user=True, **kw)

    def bind(self):
        self.assertEqual(self.cli(self.init+self.pins)['service_id'], self.sid)
        result = self.cli(['version-status', '--state', str(self.state)])
        self.assertEqual(result['initial_resource_sha256'], self.pin)
        self.assertNotIn(str(self.directory), json.dumps(result))
        return (self.state/'native.json').read_bytes()

    def checked(self):
        value = self.run_args(self.entry)
        self.assertEqual(value['state'], 'STOPPED')
        self.assertEqual(value['resource_binding_sha256'], self.pin)
        status = old.status(self.directory)
        self.assertTrue(status['outer_empty'] and status['service_empty'])

    def test_real_check_and_unprivileged_refusals(self):
        config = self.bind()
        self.checked()
        self.run_args(self.entry, user=True, denied=True)
        for flags in ([], self.pins[-2:]):
            self.cli(['check', '--state', str(self.state), *flags], denied=True)
        self.assertEqual((self.state/'native.json').read_bytes(), config)
        self.assertEqual(self.cli(['status', '--state', str(self.state)])['state'], 'STOPPED')
        self.assertEqual(self.cli(['stop', '--state', str(self.state)])['state'], 'STOPPED')

    def test_unbound_and_partial_init(self):
        for pins in (self.pins[:-2], self.pins[2:], self.pins[:-1]+['0'*64]):
            self.cli(self.init+pins, denied=True)
            self.assertFalse(self.state.exists())
        self.cli(self.init)
        self.run_args(self.entry, denied=True)
        self.assertEqual(self.cli(['check', '--state', str(self.state)])['state'], 'STOPPED')

    def test_stale_or_revoked(self):
        config = self.bind()
        with old.exclusive(self.directory):
            self.run_args(self.entry, denied=True)
        for index, bad in ((1, 'shell'), (5, str(uuid.uuid4())), (7, '0'*64)):
            args = self.entry.copy()
            args[index] = bad
            self.run_args(args, denied=True)
        self.run_args(self.entry+['--command', '/bin/false'], denied=True)
        self.run_args(self.entry, extra=dict(Q4T_MANAGED_LEASE_FD='5'), denied=True)
        self.checked()
        removed = old.remove(self.directory)
        self.assertTrue(removed['history_retained'])
        self.run_args(self.entry, denied=True)
        self.assertEqual((self.state/'native.json').read_bytes(), config)
        self.assertEqual(self.cli(['stop', '--state', str(self.state)])['state'], 'STOPPED')

    def test_association_publication_and_limit_drift(self):
        self.bind()
        marker = self.directory/'admin/device-association-bound.json'
        marker.touch(mode=0o600)
        self.run_args(self.entry, denied=True)
        marker.unlink()
        public = self.directory/old.PUBLIC
        bad = deepcopy(self.public)
        bad['revision'] += 1
        public.write_bytes(ledger.canonical(bad))
        self.run_args(self.entry, denied=True)
        public.write_bytes(ledger.canonical(self.public))
        with kernel.Scope(self.public['record']) as scope:
            kernel.write(scope.fds['service'], 'pids.max', 40)
            try:
                self.run_args(self.entry, denied=True)
            finally:
                kernel.write(scope.fds['service'], 'pids.max', 48)
        self.checked()

    def test_foreign_binding_same_service(self):
        self.bind()
        other = self.parent/'other'
        pub = old.initialize(other, self.sid, self.uid, self.gid, self.selected)
        args = self.entry.copy()
        args[3] = str(other)
        args[7] = ledger.digest(dict(directory=str(other), publication=pub))
        self.run_args(args, denied=True)
        old.remove(other)
        self.checked()

    def test_substituted_program(self):
        self.bind()
        other = self.parent/'pair'
        other.mkdir()
        other.chmod(0o755)
        sibling = other/ENTER.name
        shutil.copy(ENTER, sibling)
        sibling.chmod(0o755)
        wrong = other/'q4t'
        wrong.write_bytes(b'not an executable')
        wrong.chmod(0o755)
        rejection = self.run_args([str(sibling), *self.entry[1:]], denied=True)
        self.assertIn(b'matching native engine required', rejection)
        self.checked()

    def test_bound_upgrade_and_rollback(self):
        original = self.bind()
        peer = self.parent/'next'
        peer.mkdir()
        peer.chmod(0o755)
        for name in ['q4t', 'q4t-guardian', 'q4t-resource-enter']:
            shutil.copy(ENGINE.parent/name, peer/name)
            (peer/name).chmod(0o755)

        def sha(name):
            return hashlib.sha256((peer/name).read_bytes()).hexdigest()

        state = ['--state', str(self.state)]
        selection = self.cli(['version-status', *state])['selection']
        result = self.run_args([str(peer/'q4t'), 'service', 'upgrade', *state,
                                '--expected-selection', selection, '--engine-sha256', sha('q4t'),
                                '--guardian-sha256', sha('q4t-guardian')], user=True)
        self.assertEqual(result['initial_resource_sha256'], self.pin)
        self.run_args(self.entry, denied=True)
        self.run_args([str(peer/ENTER.name), *self.entry[1:]])
        self.cli(['rollback', *state, '--expected-selection', result['selection']])
        self.assertEqual((self.state/'native.json').read_bytes(), original)
        self.checked()


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) < 2:
        raise SystemExit('Supply a trusted directory with the matching native programs')
    directory = Path(sys.argv.pop(1)).resolve(strict=True)
    ENTER = directory/'q4t-resource-enter'
    ENGINE = directory/'q4t'
    unittest.main(verbosity=2)
