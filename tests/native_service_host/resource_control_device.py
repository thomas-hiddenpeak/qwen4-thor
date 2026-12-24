"""Test control ownership with two disposable states and the CPU fake model."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import ledger, resource_kernel as kernel, test_resource_install


class Control(test_resource_install.InstallationFixture):
    def test_distinct_states_with_same_installation(self):
        self.exercise(False)

    def test_final_admission_loss(self):
        self.exercise(True)

    def exercise(self, late):
        self.selected = kernel.policy(192, 256, 48)
        pub = self.initialize()
        digest = ledger.digest(dict(directory=str(self.directory), publication=pub))
        work = self.parent/'work'
        work.mkdir(mode=0o700)
        model = work/'model'
        (model/'ple').mkdir(parents=True)
        for path in [model, model/'ple']:
            path.chmod(0o755)
        for name in ('config.json', 'tokenizer.json', 'tokenizer_config.json',
                     'test.safetensors', 'ple/test.bin'):
            (model/name).write_bytes(b'{}')
            (model/name).chmod(0o644)
        lease = work/'lease'
        lease.touch()
        for path in (work, lease):
            os.chown(path, self.uid, self.gid)

        def invoke(state, action, extra=(), refused=False):
            args = [str(ENGINE), 'service', action, '--state', str(state), *extra]
            p = subprocess.run(args, capture_output=True, timeout=10, env={'PATH': '/nonexistent'},
                               stdin=subprocess.DEVNULL, user=self.uid, group=self.gid, extra_groups=[])
            if refused:
                self.assertEqual(p.returncode, 1, 'control reached a different state')
                self.assertFalse(p.stdout)
                return
            self.assertEqual(p.returncode, 0, p.stderr[-200:])
            return json.loads(p.stdout)

        owner, other = work/'owner', work/'other'
        for state in (owner, other):
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0))
                port = reservation.getsockname()[1]
            invoke(state, 'init', ['--lease', str(lease), '--model-dir', str(model),
                                   '--port', str(port), '--resource-directory', str(self.directory),
                                   '--service-id', self.sid, '--resource-binding-sha256', digest])
        block = owner/'hold-entry'
        if late:
            block.touch()
        # Only the CPU fixture runs here. Its executable also handles "serve".
        with kernel.Scope(pub['record']) as scope:
            fd = scope.join_descriptor('outer')
        try:
            member = Path(__file__).with_name('resource_device.py')
            args = [sys.executable, '-IB', str(member), '--member', str(self.directory),
                    str(fd), str(self.uid), str(self.gid), str(ENGINE), 'service', 'run',
                    '--state', str(owner), '--resource-binding-sha256', digest]
            process = subprocess.Popen(args, pass_fds=(fd,), env={'PATH': '/nonexistent'},
                                       stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       stdout=subprocess.PIPE)
            self.processes.append(process)
        finally:
            os.close(fd)
        try:
            if late:
                self.admission_loss(owner, work, block, invoke)
            end = time.monotonic()+12
            while time.monotonic() < end:
                if process.poll() is not None:
                    self.fail(process.communicate()[1][-240:])
                if invoke(owner, 'status')['business_ready']:
                    break
                time.sleep(.08)
            else:
                self.fail('CPU service did not become ready')
            if late:
                recovered = invoke(owner, 'status')
                self.assertEqual(recovered['controller_generation'], 1)
                self.assertEqual(recovered['model_generation'], 2)
                self.assertEqual((work/'executed').read_text().splitlines(), ['start'])
            invoke(other, 'stop', refused=True)
            invoke(other, 'status', refused=True)
            self.assertTrue(invoke(owner, 'status')['business_ready'])
        finally:
            if process.poll() is None:
                invoke(owner, 'stop')
                process.wait(timeout=10)
        self.assertEqual(process.returncode, 0)
        self.assertTrue(invoke(other, 'status')['stop_durable'])

    def admission_loss(self, owner, work, block, invoke):
        def current():
            return json.loads((owner/'native-ledger.json').read_bytes())['payload']

        end = time.monotonic()+10
        while time.monotonic() < end and not (owner/'entry-waiting').exists():
            time.sleep(.01)
        self.assertTrue((owner/'entry-waiting').exists())
        before = current()
        self.assertEqual(before['active']['model']['phase'], 'spawned')
        published = self.directory/'resource.json'
        hidden = self.directory/'withheld'
        published.rename(hidden)
        try:
            block.unlink()
            end = time.monotonic()+6
            while time.monotonic() < end:
                value = current()
                self.assertEqual(value['last_failure'], before['last_failure'])
                if value['active']['model'] is None:
                    status = invoke(owner, 'status')
                    health = status.get('controller_health') or {}
                    if health.get('reason') == 'resource_admission':
                        self.assertEqual(status['state'], 'WAIT_DEPENDENCY')
                        break
                time.sleep(.02)
            else:
                self.fail('admission wait did not retire the grant')
            self.assertFalse((work/'executed').exists())
            self.assertEqual(value['generations']['model'], 1)
            self.assertIsNone(value['quarantine'])
        finally:
            hidden.rename(published)


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit('Supply only the trusted native_contracts CPU fixture')
    ENGINE = Path(sys.argv.pop()).resolve(strict=True)
    if ENGINE.name != 'native_contracts':
        raise SystemExit('Only the CPU fake model is allowed')
    unittest.main(verbosity=2)
