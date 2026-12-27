"""CPU contracts for strict monitoring with one NVML initialization per lease."""
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import gpu_exclusive as guard
import nvml_process_query as monitor


# A separate interpreter imports this test NVML binding. Its independent call
# log proves a new hardware enumeration occurs for each requested snapshot.
BINDING = """
import json
from pathlib import Path
import time
from types import SimpleNamespace

directory = Path(__file__).parent

class DeviceError(Exception):
    value = 15

def invoke(name):
    with (directory/'calls').open('a') as stream:
        print(name, file=stream, flush=True)
    state = json.loads((directory/'state').read_text())
    if state.get('stall') == name:
        time.sleep(20)
    if state.get('error') == name:
        raise DeviceError('test device failure')
    return state

def nvmlInit():
    invoke('init')

def nvmlShutdown():
    invoke('shutdown')

def nvmlDeviceGetCount():
    return len(invoke('count')['devices'])

def nvmlDeviceGetHandleByIndex(index):
    invoke('handle' + str(index))
    return index

def nvmlDeviceGetComputeRunningProcesses_v3(index):
    state = invoke('compute' + str(index))
    rows = state['devices'][index]
    if (directory/'started').exists():
        rows = [[state['foreign'], 321]]
    return [SimpleNamespace(pid=pid, usedGpuMemory=used) for pid, used in rows]
"""


class SessionTests(unittest.TestCase):
    def setUp(self):
        work = guard.ROOT / '.q4t-work/gpu-exclusive-tests'
        work.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        (self.base/'pynvml.py').write_text(BINDING)
        self.state([[]])
        env = patch.dict(os.environ, PYTHONPATH=str(self.base))
        env.start()
        self.addCleanup(env.stop)

    def state(self, devices, **flags):
        path = self.base/'update'
        path.write_text(json.dumps(dict(devices=devices, **flags)))
        path.replace(self.base/'state')

    def session(self, timeout=1.5):
        session = monitor.LeaseSession(timeout)
        def clean():
            if session.process.returncode is None:
                session.close()
        self.addCleanup(clean)
        return session

    def test_snapshots_reenumerate_visible_devices_and_processes(self):
        self.state([[[111, 12]], [[111, 2**64-1], [222, 99]]])
        session = self.session()
        first = session.query()
        self.state([[[333, 456]]])
        second = session.query()
        self.state([[]])
        third = session.query()
        end = session.close()
        self.assertEqual([row['pids'] for row in (first, second, third)],
                         [[111, 222], [333], []])
        self.assertEqual(first['process_memory'][1]['used_bytes'], None)
        self.assertEqual(second['process_memory'], [dict(device=0, pid=333, used_bytes=456)])
        self.assertEqual((self.base/'calls').read_text().splitlines(), [
            'init', 'count', 'handle0', 'compute0', 'handle1', 'compute1',
            'count', 'handle0', 'compute0', 'count', 'handle0', 'compute0', 'shutdown'])
        receipt = dict(status='COMPLETED', child_returncode=0, compute_backend='nvml',
                       nvml_worker_lifetime='lease', nvml_session=end)
        samples = [first, second, third]
        self.assertLess(first['monotonic'], second['monotonic'])
        self.assertLess(second['monotonic'], third['monotonic'])
        monitor.verify_lease_samples(receipt, samples)
        changes = [('request_id', first['request_id']), ('api_calls', first['api_calls']),
                   ('worker_pid', end['worker_pid']+1), ('process_memory', None)]
        for field, invalid in changes:
            with self.subTest(field=field), self.assertRaises(ValueError):
                monitor.verify_lease_samples(receipt, [first, dict(second, **{field:invalid}), third])
        for field, invalid in [('worker_reaped', False), ('worker_returncode', -9),
                               ('queries', 1), ('shutdown', third)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                monitor.verify_lease_samples(dict(receipt, nvml_session=dict(end, **{field:invalid})), samples)
        self.assertNotIn('returncode', second)
        self.assertEqual(session.process.returncode, 0)

    def test_error_after_success_is_not_an_empty_or_cached_sample(self):
        session = self.session()
        self.assertEqual(session.query()['status'], 'OK')
        self.state([[]], error='compute0')
        row = session.query()
        self.assertEqual((row['status'], row['pids'], row['error']['nvml_code']), ('ERROR', None, 15))
        self.assertEqual(row['api_calls'][-1], 'compute_v3[0]')
        with self.assertRaises(RuntimeError):
            session.query()
        end = session.close()
        self.assertTrue(end['worker_reaped'])
        self.assertEqual((end['status'], end['completed_queries'], end['queries']), ('ABORTED', 1, 2))

    def test_deadline_covers_init_query_and_shutdown_and_reaps_worker(self):
        for stall, api in [('init','init'), ('compute0','compute_v3[0]'), ('shutdown','shutdown')]:
            with self.subTest(stall=stall):
                self.state([[]], stall=stall)
                session = self.session(.4)
                row = session.query()
                end = session.close()
                if stall == 'shutdown':
                    self.assertEqual(row['status'], 'OK')
                    row = end['shutdown']
                    self.assertEqual(end['status'], 'ERROR')
                self.assertEqual((row['status'], row['api_calls'][-1]), ('TIMEOUT', api))
                self.assertLess(row['seconds'], 1.5)
                self.assertTrue(end['worker_reaped'])
                self.assertNotEqual(end['worker_returncode'], 0)

    def test_worker_exit_and_corrupt_response_fail_closed(self):
        session = self.session()
        session.process.kill()
        session.process.wait(2)
        self.assertEqual(session.query()['status'], 'PROTOCOL_ERROR')
        self.assertTrue(session.close()['worker_reaped'])
        session = self.session()
        with patch.object(monitor, 'receive_frame', return_value={'request_id': 'stale'}):
            row = session.query()
        self.assertEqual((row['status'], row['pids']), ('PROTOCOL_ERROR', None))
        self.assertTrue(session.close()['worker_reaped'])

    def test_frame_size_eof_and_partial_deadline(self):
        for payload, close, error in [(b'\x00'*4, False, ValueError),
                ((5<<20).to_bytes(4, 'big'), False, ValueError),
                (b'\x00\x00', True, EOFError), (b'\x00\x00', False, TimeoutError)]:
            a, b = socket.socketpair()
            with a, b, self.subTest(error=error):
                a.sendall(payload)
                if close:
                    a.shutdown(socket.SHUT_WR)
                with self.assertRaises(error):
                    monitor.receive_frame(b, time.monotonic()+.05)

    def test_foreign_context_aborts_only_the_owned_child(self):
        with subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(20)']) as foreign:
            try:
                self.state([[]], foreign=foreign.pid)
                command = [sys.executable, '-B', '-c',
                           'import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(20)',
                           str(self.base/'started')]
                with patch.object(guard, 'gpu_command', return_value=False):
                    code = guard.run_guard(command, self.base/'out', self.base/'lock',
                        interval=.02, grace=.2, compute_backend='nvml', nvml_session=True)
                end = json.loads((self.base/'out/exit.json').read_text())
                self.assertEqual((code, end['status'], end['reason']),
                                 (75, 'ENV_ABORT', 'competing workload during lease'))
                self.assertTrue(end['nvml_session']['worker_reaped'])
                self.assertIsNone(foreign.poll())
                self.assertNotEqual(end['child_returncode'], 0)
            finally:
                foreign.terminate()

    def test_guard_reports_driver_failure_before_launch_and_during_shutdown(self):
        for api in ('init', 'shutdown'):
            with self.subTest(api=api):
                self.state([[]], error=api)
                out = self.base/api
                marker = self.base/('ran-' + api)
                command = [sys.executable, '-B', '-c',
                           'import pathlib,sys; pathlib.Path(sys.argv[1]).touch()', str(marker)]
                with patch.object(guard, 'gpu_command', return_value=False):
                    code = guard.run_guard(command, out, self.base/'lock', interval=.02,
                                           compute_backend='nvml', nvml_session=True)
                end = json.loads((out/'exit.json').read_text())
                self.assertEqual((code, end['status']), (75, 'ENV_ABORT'))
                self.assertEqual(marker.exists(), api == 'shutdown')
                self.assertTrue(end['nvml_session']['worker_reaped'])
                if api == 'init':
                    self.assertIsNone(end['child_returncode'])
                    self.assertNotIn('monitor_cleanup_error', end)
                else:
                    self.assertEqual(end['child_returncode'], 0)
                    self.assertEqual(end['nvml_session']['shutdown']['error']['nvml_code'], 15)
                with (self.base/'lock').open() as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_worker_created_only_under_an_acquired_strict_lease(self):
        (self.base/'lock.recovery-required').touch()
        with patch.object(monitor, 'LeaseSession') as start:
            code = guard.run_guard(['never-launched'], self.base/'out', self.base/'lock',
                                  compute_backend='nvml', nvml_session=True)
            self.assertEqual(code, 75)
            start.assert_not_called()
            (self.base/'lock.recovery-required').unlink()
            with (self.base/'lock').open() as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                code = guard.run_guard(['never-launched'], self.base/'busy', self.base/'lock',
                                       compute_backend='nvml', nvml_session=True)
                self.assertEqual(code, 75)
                end = json.loads((self.base/'busy/exit.json').read_text())
                self.assertEqual(end['status'], 'LEASE_BUSY')
            for backend, managed in [('nvidia-smi', None), ('nvml', object())]:
                with self.assertRaises(ValueError):
                    guard.run_guard([], self.base/'unused', self.base/'lock',
                        compute_backend=backend, managed_monitor=managed, nvml_session=True)
            start.assert_not_called()
