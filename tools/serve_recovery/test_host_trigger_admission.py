"""Deterministic Thor tests for authorization changes during host entry."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import host_install as host, host_systemd as adapter
from tools.serve_recovery import test_host_systemd_live as live


# Only the synthetic CPU package receives this observer. Pause immediately
# after native dispatch for daemon commands, or on return from issuer setup.
# Stop at resource entry so even a regressing helper cannot start a model.
ENTRY_OBSERVER = '''
if os.geteuid() == 0 and {'--ensure', '--enter', '--start'}.intersection(sys.argv):
    import socket
    from tools.serve_recovery import cold_host
    test_directory = Path(sys.argv[sys.argv.index('--directory') + 1])
    test_channel = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    test_channel.settimeout(20)
    at_dispatch = '--daemon' in sys.argv
    def pause_entry(result):
        test_channel.connect(str(test_directory/'admin'/'admission-test.sock'))
        checkpoint = dict(pid=os.getpid(), invocation=os.environ.get('INVOCATION_ID'),
                          bootstrap=result)
        test_channel.sendall(json.dumps(checkpoint).encode())
        if test_channel.recv(32) != b'continue':
            raise RuntimeError('CPU test checkpoint cancelled')
    def observe_entry(frame, event, result):
        if not at_dispatch and event == 'return' and frame.f_code is cold_host.ensure.__code__ and result is not None:
            pause_entry(result)
        if event == 'call' and frame.f_code is resource_launch.enter.__code__:
            sys.setprofile(None)
            print(json.dumps(dict(status='TEST_RESOURCE_ENTRY', pid=os.getpid())), flush=True)
            raise SystemExit(0)
    sys.setprofile(observe_entry)
    if at_dispatch:
        pause_entry(None)

'''


class AdmissionTests(live.RuntimeFixture):
    prepare_mode = 'prepare-trigger-admission'

    def business_state(self):
        return {name: hashlib.sha256(raw).hexdigest()
                for name, raw in self.fixture.state_files().items()}

    def unit_reply(self, invocation):
        self.assertRegex(invocation, r'^[0-9a-f]{32}$')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            raw = subprocess.check_output(
                ['/usr/bin/journalctl', '--no-pager', '-q', '-o', 'cat',
                 '_SYSTEMD_INVOCATION_ID=' + invocation], timeout=3)
            rows = [json.loads(line) for line in raw.splitlines() if line.startswith(b'{')]
            if rows:
                self.assertEqual(len(rows), 1)
                return rows[0]
            time.sleep(.05)
        self.fail('no output from the selected systemd invocation')

    def run_case(self, action, expected, *, native=False, operation='ensure', dispatch=False):
        fixture = self.fixture
        if operation != 'start':
            fixture.helper('running')
        before = self.business_state()
        if not native:
            self.registered = True
            adapter.install(fixture.host, 'runtime')
        path = fixture.host/'admin'/'admission-test.sock'
        self.addCleanup(path.unlink, missing_ok=True)
        process = None
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
            listener.settimeout(18)
            listener.bind(str(path))
            listener.listen()
            if native:
                script = fixture.host/'source/tools/serve_recovery/host_entry.py'
                args = [script, '--' + operation, '--directory', fixture.host]
                if dispatch:
                    args = [Path(__file__).with_name('test_host_install.py'), '--entry',
                            fixture.host, operation, '--daemon']
                process = subprocess.Popen(
                    [sys.executable, '-IB', *args],
                    env=host.environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                fixture.processes.append(process)
            else:
                adapter.configure(fixture.host, enabled=True)
            peer, _ = listener.accept()
            with peer:
                peer.settimeout(7)
                checkpoint = json.loads(peer.recv(4096))
                self.assertEqual(checkpoint['bootstrap'], None if dispatch else
                                 {'selected': False, 'model_actions': False})
                if native:
                    policy = lambda: host.load(fixture.host)
                    configure = host.configure
                else:
                    policy = lambda: adapter.load(fixture.host, host.load(fixture.host))
                    configure = adapter.configure
                initial = policy()
                for enabled in action:
                    configure(fixture.host, enabled=enabled)
                final = policy()
                peer.sendall(b'continue')
                if process is not None:
                    out, err = process.communicate(timeout=8)
                    self.assertEqual(err, b'')
                    reply = json.loads(out)
                else:
                    reply = self.unit_reply(checkpoint['invocation'])
        if not native:
            adapter.configure(fixture.host, enabled=False)
            self.wait_inactive(self.names[0])
        path.unlink()
        after = self.business_state()
        self.note('admission', native=native, operation=operation, dispatch=dispatch, edits=action,
                  returncode=process.returncode if native else None, before=before, after=after,
                  initial_revision=initial['revision'], final_revision=final['revision'],
                  initial_enabled=initial['enabled'], final_enabled=final['enabled'],
                  checkpoint=checkpoint, reply=reply)
        self.assertEqual(before, after)
        if expected == 'TEST_RESOURCE_ENTRY':
            self.assertEqual(reply, {'status': expected, 'pid': checkpoint['pid']})
        else:
            self.assertEqual(reply, {'status': 'NO_ACTION', 'reason': expected, 'model_actions': False})
        if native:
            rejected_manual = operation != 'ensure' and expected != 'TEST_RESOURCE_ENTRY'
            self.assertEqual(process.returncode, 1 if rejected_manual else 0)

    def test_disable_with_helper_in_flight(self):
        self.run_case([False], 'trigger_disabled')

    def test_rearm_does_not_authorize_an_older_timer_invocation(self):
        self.run_case([False, True], 'trigger_changed')
        self.run_case([], 'TEST_RESOURCE_ENTRY')

    def test_repeating_enable_keeps_the_same_admission(self):
        self.run_case([True], 'TEST_RESOURCE_ENTRY')

    def test_native_rearm_retires_pending_ensure(self):
        self.run_case([False, True], 'host_changed', native=True)

    def test_native_disable_with_helper_in_flight(self):
        self.run_case([False], 'host_disabled', native=True)

    def test_native_ensure_without_a_trigger(self):
        self.run_case([], 'TEST_RESOURCE_ENTRY', native=True)

    def test_rearm_retires_pending_manual_start_while_stopped(self):
        self.run_case([False, True], 'host_changed', native=True, operation='start')
        self.run_case([], 'TEST_RESOURCE_ENTRY', native=True, operation='start')

    def test_rearm_retires_pending_manual_enter_while_running(self):
        self.run_case([False, True], 'host_changed', native=True, operation='enter')
        self.run_case([True], 'TEST_RESOURCE_ENTRY', native=True, operation='enter')

    def test_disable_retires_pending_manual_start(self):
        self.run_case([False], 'host_disabled', native=True, operation='start')

    def test_native_start_preserves_admission_across_protected_exec(self):
        self.run_case([False, True], 'host_changed', native=True, operation='start', dispatch=True)
        self.run_case([True], 'TEST_RESOURCE_ENTRY', native=True, operation='start', dispatch=True)

    def test_native_ensure_preserves_admission_across_protected_exec(self):
        self.run_case([False, True], 'host_changed', native=True, dispatch=True)


if __name__ == '__main__':
    unittest.main(module=None)
