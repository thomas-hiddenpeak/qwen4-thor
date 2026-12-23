"""CPU-only lease, fail-closed monitoring, and ownership contracts."""
import fcntl
import errno
import contextlib
import io
import json
import signal
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import gpu_exclusive as guard

WORK = guard.ROOT / '.q4t-work/gpu-exclusive-tests'


class ExclusiveTests(unittest.TestCase):
    def test_isolated_package_import_resolves_the_shared_lock(self):
        script = """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from tools.evalscope import gpu_exclusive as guard
assert Path(guard.nvml_process_query.__file__).parent == Path(guard.__file__).parent
assert guard.open_log.__module__ == 'tools.evalscope.bounded_log'
print(guard.common_lock())
"""
        result = subprocess.run(
            [sys.executable, '-I', '-B', '-c', script, str(guard.ROOT)],
            capture_output=True, text=True, check=True, timeout=10)
        self.assertEqual(Path(result.stdout.strip()), guard.common_lock())

    def test_isolated_guard_script_loads_its_helpers(self):
        result = subprocess.run(
            [sys.executable, '-I', '-B', guard.__file__, '--help'],
            capture_output=True, text=True, check=True, timeout=10)
        self.assertIn('--inherit-lease', result.stdout)

    def test_cli_retention_is_opt_in_and_preserves_the_child_arguments(self):
        for flags, expected in (([], None), (['--log-max-bytes', '4194304'], 4194304)):
            argv = ['guard', '--output', str(WORK/'cli'), *flags,
                    '--inherit-lease', '--', 'child', '--owned-argument']
            with self.subTest(flags=flags), patch.object(sys, 'argv', argv), \
                 patch.object(signal, 'signal'), patch.object(guard, 'common_lock'), \
                 patch.object(guard, 'run_guard', return_value=0) as run:
                with self.assertRaises(SystemExit) as done:
                    guard.main()
                self.assertEqual(done.exception.code, 0)
                self.assertEqual(run.call_args.args[0], ['child', '--owned-argument'])
                self.assertEqual(run.call_args.kwargs['log_max_bytes'], expected)
                self.assertTrue(run.call_args.kwargs['inherit_lease'])

    def test_invalid_log_limit_does_not_consume_the_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/'evidence'
            with self.assertRaisesRegex(ValueError, '64KiB'):
                guard.run_guard(['unused'], out, Path(tmp)/'lock', log_max_bytes=65535)
            self.assertFalse(out.exists())

    def test_explicit_capability_fds_survive_strict_managed_child_and_are_not_consumed(self):
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        os.write(write_fd, b'one-use'); os.close(write_fd)
        with self.lock.open('w+') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code = 'import os; assert os.read('+str(read_fd)+', 32)==b"one-use"'
            with patch.object(guard, 'inspect', return_value={'conflicts': []}):
                rc = guard.run_guard([sys.executable, '-c', code], self.out, self.lock,
                    interval=.01, grace=1, lease_fd=held.fileno(), inherit_lease=True,
                    inherited_fds=(read_fd,))
            self.assertEqual(rc, 0)
            self.assertEqual(self.outcome()['explicit_inherited_fd_count'], 1)
            self.assertEqual(os.read(read_fd, 1), b'')
            with self.lock.open('r+') as probe, self.assertRaises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_invalid_or_implicit_capability_transfer_never_starts_any_query(self):
        for fds, managed in [((1,), True), ((5, 5), True), (tuple(range(3, 12)), True),
                             ((3,), False), ((999999,), True)]:
            with self.subTest(fds=fds), patch.object(guard, 'inspect') as scan, \
                 patch.object(guard.subprocess, 'Popen') as child:
                with self.assertRaises((ValueError, OSError)):
                    guard.run_guard(['must-not-run'], self.out, self.lock,
                                    inherit_lease=managed, inherited_fds=fds)
                scan.assert_not_called(); child.assert_not_called()
            self.assertFalse(self.out.exists())

    def test_missing_pidfd_api_aborts_without_child_or_monitor(self):
        for module, name in [(guard.os, 'pidfd_open'),
                             (guard.signal, 'pidfd_send_signal')]:
            for external in (False, True):
                with self.subTest(api=name, external=external):
                    self.out = self.root / f'{name}-{external}'
                    with self.lock.open('a+') as held:
                        if external:
                            fcntl.flock(held, fcntl.LOCK_EX)
                        with patch.object(module, name, None, create=True), \
                                patch.object(guard, 'inspect') as scan, \
                                patch.object(guard.subprocess, 'Popen') as launch, \
                                patch.object(guard, 'stop_owned') as cleanup:
                            code = guard.run_guard(['must-not-run'], self.out,
                                self.lock, lease_fd=held.fileno() if external
                                else None)
                            launch.assert_not_called()
                            scan.assert_not_called()
                            cleanup.assert_not_called()
                        self.assertEqual(code, 75)
                        self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
                        self.assertIsNone(self.outcome()['child_returncode'])
                        self.assertIn(name, self.outcome()['reason'])
                        with self.lock.open() as probe:
                            if external:
                                with self.assertRaises(BlockingIOError):
                                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            else:
                                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_kernel_pidfd_failure_aborts_and_closes_probe(self):
        for api in ['open', 'signal']:
            with self.subTest(api=api):
                self.out = self.root / api
                module = guard.os if api == 'open' else guard.signal
                name = 'pidfd_open' if api == 'open' else 'pidfd_send_signal'
                with patch.object(module, name,
                                  side_effect=OSError(errno.ENOSYS, 'no pidfd')), \
                        patch.object(guard.os, 'close', wraps=os.close) as close, \
                        patch.object(guard, 'inspect') as scan, \
                        patch.object(guard.subprocess, 'Popen') as launch:
                    code = guard.run_guard(['must-not-run'], self.out, self.lock)
                    launch.assert_not_called()
                    scan.assert_not_called()
                    if api == 'signal':
                        close.assert_called_once()
                        with self.assertRaises(OSError):
                            os.fstat(close.call_args.args[0])
                    else:
                        close.assert_not_called()
                self.assertEqual(code, 75)
                self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
                self.assertIsNone(self.outcome()['child_returncode'])
                self.assertIn('pidfd', self.outcome()['reason'])

    def test_successful_pidfd_probe_uses_signal_zero_and_closes(self):
        with patch.object(guard.os, 'pidfd_open', wraps=os.pidfd_open) as opened, \
                patch.object(guard.signal, 'pidfd_send_signal',
                             wraps=signal.pidfd_send_signal) as sent, \
                patch.object(guard.os, 'close', wraps=os.close) as closed:
            guard.require_pidfd_support()
        opened.assert_called_once_with(os.getpid())
        sent.assert_called_once_with(closed.call_args.args[0], 0)
        closed.assert_called_once()
        with self.assertRaises(OSError):
            os.fstat(closed.call_args.args[0])

    def test_default_backend_is_nvml(self):
        with patch.object(guard.nvml_process_query, 'query', return_value={
                'status': 'OK', 'pids': [], 'request_id': 'test'}) as query, \
                patch.object(guard, 'processes', return_value={}):
            code = guard.run_guard([sys.executable, '-c', 'pass'], self.out,
                                   self.lock, interval=.01, grace=1)
        self.assertEqual(code, 0)
        self.assertEqual(self.outcome()['compute_backend'], 'nvml')
        self.assertGreaterEqual(query.call_count, 2)

    def test_nvml_guard_success_and_monitor_failure(self):
        ok = dict(status='OK', pids=[], request_id='test')
        for failure in (False, True):
            with self.subTest(failure=failure):
                out = self.root / str(failure)
                calls = [0]

                def query(**_):
                    calls[0] += 1
                    if failure and calls[0] > 1:
                        return dict(status='TIMEOUT', pids=None, request_id='test')
                    return ok

                with patch.object(guard.nvml_process_query, 'query',
                                  side_effect=query), \
                        patch.object(guard, 'processes', return_value={}):
                    code = guard.run_guard(
                        [sys.executable, '-c', 'import time; time.sleep(.05)'],
                        out, self.lock, interval=.01, grace=1,
                        compute_backend='nvml')
                self.assertEqual(code, 75 if failure else 0)
                status = json.loads((out / 'exit.json').read_text())
                self.assertEqual(status['compute_backend'], 'nvml')
                self.assertEqual(status['status'],
                                 'ENV_ABORT' if failure else 'COMPLETED')
                self.assertIsNotNone(status['child_returncode'])

    def test_nvml_backend_failure_aborts_before_launch_and_records_query(self):
        for status in ['ERROR', 'TIMEOUT', 'PROTOCOL_ERROR', 'CLEANUP_FAILED']:
            with self.subTest(status=status):
                out = self.root / status
                result = dict(status=status, pids=None, request_id='test')
                with patch.object(guard.nvml_process_query, 'query',
                                  return_value=result), \
                        patch.object(guard.subprocess, 'Popen') as launch:
                    code = guard.run_guard(['must-not-run'], out, self.lock,
                                           compute_backend='nvml')
                    launch.assert_not_called()
                self.assertEqual(code, 75)
                self.assertEqual(json.loads((out / 'exit.json').read_text())[
                    'status'], 'ENV_ABORT')
                self.assertEqual(json.loads((out / 'nvml-queries.jsonl').read_text()),
                                 result)

    def test_nvml_backend_preserves_owned_and_foreign_detection(self):
        records = {10: {'pgid': 5, 'ppid': 5, 'start_ticks': 100},
                   20: {'pgid': 20, 'ppid': 1, 'start_ticks': 200}}
        with patch.object(guard.nvml_process_query, 'query', return_value={
                'status': 'OK', 'pids': [10, 20], 'request_id': 'test'}), \
                patch.object(guard, 'processes', return_value=records):
            snapshot = guard.inspect(5, compute_query=lambda: guard.nvml_pids(
                self.root / 'queries.jsonl'))
        self.assertEqual([row['pid'] for row in snapshot['conflicts']], [20])

    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / 'run'
        self.lock = self.root / 'lease'

    def outcome(self):
        return json.loads((self.out / 'exit.json').read_text())

    def test_recovery_marker_blocks_owned_and_external_lease(self):
        marker = self.lock.with_name(self.lock.name + '.recovery-required')
        for external in (False, True):
            for dangling in (False, True):
                with self.subTest(external=external, dangling=dangling):
                    self.out = self.root / f'marked-{external}-{dangling}'
                    if dangling:
                        marker.symlink_to(self.root / 'missing-journal')
                    else:
                        marker.write_text('unrestored configuration')
                    with self.lock.open('w+') as held:
                        held.write('preserve previous holder')
                        held.flush()
                        if external:
                            fcntl.flock(held, fcntl.LOCK_EX)
                        with patch.object(guard, 'inspect') as scan:
                            code = guard.run_guard(
                                ['must-not-run'], self.out, self.lock,
                                lease_fd=held.fileno() if external else None)
                            scan.assert_not_called()
                        self.assertEqual(code, 75)
                        self.assertEqual(self.outcome()['status'], 'RECOVERY_REQUIRED')
                        self.assertEqual(self.lock.read_text(), 'preserve previous holder')
                        self.assertTrue(os.path.lexists(marker))
                    marker.unlink()

    def test_unreadable_recovery_status_aborts_before_scan_or_launch(self):
        marker = self.lock.with_name(self.lock.name + '.recovery-required')
        marker.write_text('unrestored')
        original = os.lstat
        def read(path, *args, **kwargs):
            if path == marker:
                raise OSError(error, os.strerror(error), str(path))
            return original(path, *args, **kwargs)
        for error in (errno.EIO, errno.EACCES):
            for external in (False, True):
                with self.subTest(error=error, external=external), self.lock.open('w+') as held:
                    self.out = self.root / f'unknown-{error}-{external}'
                    held.write('previous owner')
                    held.flush()
                    if external:
                        fcntl.flock(held, fcntl.LOCK_EX)
                    with patch.object(os, 'lstat', side_effect=read), \
                            patch.object(guard, 'inspect', return_value={'conflicts': []}) as scan:
                        code = guard.run_guard(
                            [sys.executable, '-c', 'pass'], self.out, self.lock,
                            interval=0.01, lease_fd=held.fileno() if external else None)
                    self.assertEqual(code, 75)
                    scan.assert_not_called()
                    self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
                    self.assertIsNone(self.outcome()['child_returncode'])
                    self.assertEqual(self.lock.read_text(), 'previous owner')
                    self.assertEqual(marker.read_text(), 'unrestored')
                    with self.lock.open('r+') as probe:
                        if external:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        else:
                            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_external_lease_survives_guard_success_and_failure(self):
        for exit_code in (0, 7):
            with self.subTest(exit_code=exit_code), self.lock.open('w+') as held:
                self.out = self.root / f'run-{exit_code}'
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch.object(guard, 'inspect', return_value={'conflicts': []}):
                    code = guard.run_guard(
                        [sys.executable, '-c', f'exit({exit_code})'],
                        self.out, self.lock, interval=0.01, grace=1,
                        lease_fd=held.fileno())
                self.assertEqual(code, 0 if exit_code == 0 else 1)
                self.assertTrue(self.outcome()['external_lease'])
                self.assertEqual(json.loads(self.lock.read_text())['state'],
                                 'external_cleanup_pending')
                with self.lock.open('r+') as probe:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                events = (self.out / 'events.jsonl').read_text()
                self.assertIn('lease_guard_finished', events)
                self.assertNotIn('lease_released', events)
            with self.lock.open('r+') as probe:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_external_invalid_leases_never_start(self):
        for mode in ('unlocked', 'shared', 'wrong_inode', 'different_fd'):
            with self.subTest(mode=mode), self.lock.open('w+') as held:
                self.out = self.root / mode
                held.write('original holder')
                held.flush()
                if mode != 'unlocked':
                    fcntl.flock(held, fcntl.LOCK_SH if mode == 'shared' else
                                fcntl.LOCK_EX)
                path = self.root / 'other' if mode == 'wrong_inode' else self.lock
                with path.open('a+') as other:
                    fd = other.fileno() if mode in ('wrong_inode', 'different_fd') else held.fileno()
                    with patch.object(guard, 'inspect') as scan:
                        self.assertEqual(guard.run_guard(
                            ['must-not-run'], self.out, self.lock, lease_fd=fd), 75)
                        scan.assert_not_called()
                self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
                self.assertEqual(self.lock.read_text(), 'original holder')

    def test_external_lease_survives_cleanup_error(self):
        with self.lock.open('w+') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with patch.object(guard, 'inspect', return_value={'conflicts': []}), \
                    patch.object(guard, 'stop_owned', side_effect=RuntimeError('cleanup')):
                code = guard.run_guard([sys.executable, '-c', 'exit(0)'],
                                       self.out, self.lock, interval=0.01,
                                       lease_fd=held.fileno())
            self.assertEqual(code, 75)
            self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
            with self.lock.open('r+') as probe:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_busy_lease_does_not_start_command_or_rewrite_holder(self):
        with self.lock.open('w+') as held:
            held.write('held by another session')
            held.flush()
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(guard, 'inspect') as scan:
                code = guard.run_guard(['must-not-run'], self.out, self.lock)
                scan.assert_not_called()
            self.assertEqual(code, 75)
            self.assertEqual(self.lock.read_text(), 'held by another session')
            self.assertEqual(self.outcome()['status'], 'LEASE_BUSY')

    def test_preflight_conflict_never_launches(self):
        with patch.object(guard, 'inspect', return_value={'conflicts': [{'pid': 1}]}), \
                patch.object(guard.subprocess, 'Popen') as launch:
            self.assertEqual(guard.run_guard(['no'], self.out, self.lock), 75)
            launch.assert_not_called()
        self.assertEqual(self.outcome()['status'], 'ENV_ABORT')

    def test_query_failure_is_not_idle(self):
        with patch.object(guard, 'inspect', side_effect=RuntimeError('query failed')):
            self.assertEqual(guard.run_guard(['no'], self.out, self.lock), 75)
        self.assertIn('query failed', self.outcome()['reason'])

    def test_owned_group_excluded_unknown_compute_process_detected(self):
        records = {10: {'pgid': 5, 'argv': ['q4t', 'serve'], 'executable': '/x/q4t'},
                   20: {'pgid': 20, 'argv': ['python'], 'executable': '/x/python'}}
        with patch.object(guard, 'processes', return_value=records), \
                patch.object(guard, 'nvidia_pids', return_value={10, 20}):
            self.assertEqual([x['pid'] for x in guard.inspect(5)['conflicts']], [20])

    def test_owned_exit_between_driver_and_proc_queries(self):
        history = {}
        owned = {10: {'pgid': 5, 'start_ticks': 100}}
        with patch.object(guard, 'processes', side_effect=[owned, {}, {}]), \
                patch.object(guard, 'nvidia_pids', side_effect=[{10}, {10}, set()]):
            self.assertEqual(guard.inspect(5, history)['conflicts'], [])
            result = guard.inspect(5, history)
        self.assertEqual(result['conflicts'], [])
        self.assertEqual(result['retired_owned_contexts'][0]['identity']['start_ticks'], 100)

    def test_exit_recheck_does_not_hide_reused_pid_or_other_context(self):
        history = {10: {'pgid': 5, 'start_ticks': 100}}
        reused = {10: {'pgid': 20, 'start_ticks': 200}}
        with patch.object(guard, 'processes', side_effect=[{}, reused]), \
                patch.object(guard, 'nvidia_pids', side_effect=[{10}, {10, 30}]):
            result = guard.inspect(5, history)
        self.assertEqual({r['pid'] for r in result['conflicts']}, {10, 30})
        self.assertEqual(result['retired_owned_contexts'], [])

    def test_unknown_missing_pid_and_unreadable_owned_history_fail_closed(self):
        for records, history in [({}, {}), ({10: {'unreadable': True}},
                                           {10: {'pgid': 5, 'start_ticks': 100}})]:
            with patch.object(guard, 'processes', return_value=records), \
                    patch.object(guard, 'nvidia_pids', return_value={10}):
                self.assertEqual(guard.inspect(5, history)['conflicts'][0]['pid'], 10)

    def test_owned_stale_context_still_present_or_requery_error_fails_closed(self):
        history = {10: {'pgid': 5, 'start_ticks': 100}}
        with patch.object(guard, 'processes', return_value={}), \
                patch.object(guard, 'nvidia_pids', return_value={10}):
            self.assertEqual(guard.inspect(5, history)['conflicts'][0]['pid'], 10)
        with patch.object(guard, 'processes', return_value={}), \
                patch.object(guard, 'nvidia_pids', side_effect=[{10}, RuntimeError('query')]):
            with self.assertRaises(RuntimeError):
                guard.inspect(5, history)

    def test_stat_identity_survives_missing_executable(self):
        proc = self.root / 'proc'
        task = proc / '10'
        task.mkdir(parents=True)
        # Fields after comm: state, ppid, pgrp, ... starttime (index 19).
        fields = ['Z', '1', '5'] + ['0'] * 16 + ['123']
        (task / 'stat').write_text('10 (exiting worker) ' + ' '.join(fields))
        records = guard.processes(proc)
        self.assertEqual(records[10]['pgid'], 5)
        self.assertEqual(records[10]['start_ticks'], 123)
        self.assertTrue(records[10]['metadata_missing'])
        with patch.object(guard, 'processes', return_value=records), \
                patch.object(guard, 'nvidia_pids', return_value={10}):
            self.assertEqual(guard.inspect(5)['conflicts'], [])
            self.assertEqual(guard.inspect(6)['conflicts'][0]['pid'], 10)

    def test_real_owned_zombie_not_misclassified_as_foreign(self):
        child = subprocess.Popen([sys.executable, '-c', 'pass'],
                                 start_new_session=True)
        self.addCleanup(child.wait)
        deadline = time.monotonic() + 3
        while True:
            stat = Path(f'/proc/{child.pid}/stat').read_text()
            if stat.rsplit(')', 1)[1].split()[0] == 'Z':
                break
            if time.monotonic() >= deadline:
                self.fail('child did not become zombie')
            time.sleep(0.005)
        # Do not poll/wait before inspection: these would reap the zombie.
        self.assertFalse(Path(f'/proc/{child.pid}/exe').exists())
        with patch.object(guard, 'nvidia_pids', return_value={child.pid}):
            self.assertEqual(guard.inspect(child.pid)['conflicts'], [])
        self.assertEqual(guard.processes()[child.pid]['state'], 'Z')

    def test_detached_descendant_and_reparented_identity_are_owned(self):
        history = {}
        records = {10: {'pgid': 10, 'ppid': 1, 'start_ticks': 100},
                   11: {'pgid': 10, 'ppid': 10, 'start_ticks': 101},
                   12: {'pgid': 12, 'ppid': 11, 'start_ticks': 102}}
        with patch.object(guard, 'processes', return_value=records), \
                patch.object(guard, 'nvidia_pids', return_value={12}):
            self.assertEqual(guard.inspect(10, history)['conflicts'], [])
        records = {12: {'pgid': 12, 'ppid': 1, 'start_ticks': 102},
                   99: {'pgid': 99, 'ppid': 1, 'start_ticks': 90}}
        with patch.object(guard, 'processes', return_value=records), \
                patch.object(guard, 'nvidia_pids', return_value={12, 99}):
            self.assertEqual([r['pid'] for r in guard.inspect(10, history)['conflicts']], [99])

    def test_reused_detached_pid_is_not_owned(self):
        history = {12: {'pgid': 12, 'ppid': 11, 'start_ticks': 102}}
        with patch.object(guard, 'processes', return_value={
                12: {'pgid': 12, 'ppid': 1, 'start_ticks': 200}}), \
                patch.object(guard, 'nvidia_pids', return_value={12}):
            self.assertEqual(guard.inspect(10, history)['conflicts'][0]['pid'], 12)

    def test_child_older_than_parent_cannot_prove_ancestry(self):
        records = {10: {'pgid': 10, 'ppid': 1, 'start_ticks': 100},
                   12: {'pgid': 12, 'ppid': 10, 'start_ticks': 90}}
        with patch.object(guard, 'processes', return_value=records), \
                patch.object(guard, 'nvidia_pids', return_value={12}):
            self.assertEqual(guard.inspect(10)['conflicts'][0]['pid'], 12)

    def test_real_detached_child_cleanup_preserves_unrelated_process(self):
        ready = self.root / 'detached-pid'
        target = ("import os,signal,time; from pathlib import Path; "
                  "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                  f"p=Path({str(ready)!r}); staging=p.with_suffix('.pending'); "
                  "staging.write_text(str(os.getpid())); staging.replace(p); "
                  "time.sleep(30)")
        parent_code = ("import subprocess,sys,time; "
                       f"subprocess.Popen([sys.executable,'-c',{target!r}],start_new_session=True); "
                       "time.sleep(30)")
        parent = subprocess.Popen([sys.executable, '-c', parent_code],
                                  start_new_session=True,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(30)'])
        history = {}
        try:
            deadline = time.monotonic() + 3
            while not ready.exists():
                if time.monotonic() > deadline:
                    self.fail('detached child did not become ready')
                time.sleep(.01)
            pid = int(ready.read_text())
            with patch.object(guard, 'nvidia_pids', return_value={pid}):
                self.assertEqual(guard.inspect(parent.pid, history)['conflicts'], [])
            self.assertIn(pid, history)
            self.assertNotEqual(history[pid]['pgid'], parent.pid)
            guard.stop_owned(parent, .3, history)
            record = guard.processes().get(pid)
            self.assertTrue(record is None or record['state'] == 'Z')
            self.assertIsNone(unrelated.poll())
        finally:
            if parent.poll() is None:
                # Capture descendants before killing their parent even when a
                # readiness/assertion fails; never leave a detached fixture.
                guard.owned_processes(guard.processes(), parent.pid, history)
                parent.kill(); parent.wait()
            for pid, identity in history.items():
                guard.signal_identity(pid, identity, signal.SIGKILL)
            unrelated.terminate(); unrelated.wait()

    def test_argument_text_is_not_an_executable(self):
        self.assertFalse(guard.gpu_command(
            {'executable': '/bin/bash', 'argv': ['bash', '-c', 'q4t serve']}))
        self.assertTrue(guard.gpu_command(
            {'executable': '/x/q4t-main', 'argv': ['q4t-main', 'serve']}))

    def test_cpu_command_completes_and_releases_lease(self):
        with patch.object(guard, 'inspect', return_value={'conflicts': []}):
            code = guard.run_guard([sys.executable, '-c', 'pass'], self.out,
                                   self.lock, interval=0.01, grace=1)
        self.assertEqual(code, 0)
        self.assertEqual(self.outcome()['status'], 'COMPLETED')
        self.assertFalse(self.outcome()['performance_acceptance'])
        with self.lock.open() as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_runtime_conflict_stops_only_owned_child(self):
        unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (unrelated.terminate(), unrelated.wait()))
        snapshots = iter([{'conflicts': []}, {'conflicts': [{'pid': unrelated.pid}]}])
        with patch.object(guard, 'inspect', side_effect=lambda *args, **kwargs: next(snapshots)):
            code = guard.run_guard([sys.executable, '-c', 'import time; time.sleep(30)'],
                                   self.out, self.lock, interval=0.01, grace=1)
        self.assertEqual(code, 75)
        self.assertIsNone(unrelated.poll())
        self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
        self.assertIsNotNone(self.outcome()['child_returncode'])

    def test_cleanup_failure_propagates_nonzero_exit(self):
        with patch.object(guard, 'inspect', return_value={'conflicts': []}), \
                patch.object(guard, 'stop_owned', side_effect=RuntimeError('cleanup failed')):
            result = guard.run_guard([sys.executable, '-c', 'pass'],
                                     self.out, self.lock, interval=.01, grace=1)
        self.assertEqual(result, 75)
        self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
        self.assertIn('cleanup failed', self.outcome()['cleanup_error'])

    def test_receipt_is_invisible_until_synced_and_lease_remains_exclusive(self):
        pending = self.out / '.exit.json.pending'
        final = self.out / 'exit.json'
        real_sync = os.fsync
        def before_publish(fd):
            self.assertFalse(final.exists())
            self.assertEqual(os.fstat(fd).st_ino, pending.stat().st_ino)
            self.assertEqual(json.loads(pending.read_bytes())['status'], 'COMPLETED')
            with self.lock.open('r+') as observer, self.assertRaises(BlockingIOError):
                fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)
            real_sync(fd)
        with patch.object(guard, 'inspect', return_value={'conflicts': []}), \
                patch.object(os, 'fsync', side_effect=before_publish) as sync:
            rc = guard.run_guard([sys.executable, '-c', 'pass'], self.out, self.lock,
                                 interval=.01, grace=1)
        self.assertEqual(rc, 0)
        sync.assert_called_once()
        self.assertEqual(self.outcome()['status'], 'COMPLETED')
        self.assertFalse(pending.exists())

    def test_storage_failure_after_write_never_publishes_a_partial_receipt(self):
        final = self.out / 'exit.json'
        with patch.object(guard, 'inspect', return_value={'conflicts': []}), \
                patch.object(os, 'fsync', side_effect=OSError(errno.ENOSPC, 'full')), \
                patch('sys.stderr', new_callable=io.StringIO) as errors:
            code = guard.run_guard([sys.executable, '-c', 'pass'], self.out, self.lock,
                                   interval=.01, grace=1)
        self.assertEqual(code, 75)
        self.assertIn('Unable to publish GPU lease receipt', errors.getvalue())
        self.assertFalse(final.exists())
        self.assertFalse((self.out / '.exit.json.pending').exists())
        with self.lock.open('r+') as observer:
            fcntl.flock(observer, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_kernel_short_write_preserves_previous_terminal_bytes(self):
        pending = self.root / '.exit.json.pending'
        final = self.root / 'exit.json'
        previous = b'{"status":"COMMAND_FAILED"}\n'
        final.write_bytes(previous)
        guard.reserve_exit_receipt(pending)
        script = """
import errno, resource, signal, sys
from pathlib import Path
import gpu_exclusive as guard
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))
try:
    guard.publish_exit_receipt(Path(sys.argv[1]), {'reason':'x' * 131072})
except OSError as error:
    assert error.errno == errno.EFBIG
else:
    raise AssertionError('kernel write limit must fail')
"""
        subprocess.run([sys.executable, '-B', '-c', script, str(pending)],
                       cwd=Path(guard.__file__).parent, check=True, timeout=10)
        staged = pending.read_bytes()
        self.assertTrue(staged.startswith(b'{\n  "reason": "'))
        self.assertEqual(staged[4095:4096], b'x')
        self.assertIn(staged[4096:4097], (b'\0', b''))
        self.assertEqual(final.read_bytes(), previous)

    def test_unavailable_preallocation_and_large_busy_snapshot(self):
        holder = 'x' * (guard.EXIT_RESERVE_BYTES * 2)
        for number in (errno.ENOSPC, errno.EOPNOTSUPP):
            with self.subTest(number=number), self.lock.open('w+') as held:
                self.out = self.root / str(number)
                held.write(holder)
                held.flush()
                fcntl.flock(held, fcntl.LOCK_EX)
                with patch.object(os, 'posix_fallocate', side_effect=OSError(number, 'reserve')), \
                        patch.object(guard, 'inspect') as scan:
                    result = guard.run_guard(['never-started'], self.out, self.lock)
                self.assertEqual(result, 75)
                scan.assert_not_called()
                self.assertEqual(self.outcome()['holder_snapshot'], holder)
                self.assertEqual(self.outcome()['status'], 'LEASE_BUSY')

    def test_final_event_write_failure_records_abort_after_child_cleanup(self):
        with patch.object(guard, 'inspect', return_value={'conflicts': []}):
            real_log = guard.open_log

            @contextlib.contextmanager
            def fail_last(*args):
                with real_log(*args) as stream:
                    original_write = stream.write
                    def write(line):
                        if json.loads(line)['event'] == 'lease_released':
                            raise OSError(errno.ENOSPC, 'event volume full')
                        return original_write(line)
                    with patch.object(stream, 'write', side_effect=write):
                        yield stream

            with patch.object(guard, 'open_log', fail_last):
                code = guard.run_guard([sys.executable, '-c', 'pass'], self.out,
                                       self.lock, interval=.01, grace=1)
        self.assertEqual(code, 75)
        self.assertEqual(self.outcome()['status'], 'ENV_ABORT')
        self.assertEqual(self.outcome()['child_returncode'], 0)
        self.assertIn('event volume full', self.outcome()['lease_close_error'])

    def test_command_failure_is_not_environment_failure(self):
        with patch.object(guard, 'inspect', return_value={'conflicts': []}):
            self.assertEqual(guard.run_guard([sys.executable, '-c', 'exit(7)'],
                                            self.out, self.lock, interval=0.01, grace=1), 1)
        self.assertEqual(self.outcome()['status'], 'COMMAND_FAILED')
        self.assertEqual(self.outcome()['child_returncode'], 7)


if __name__ == '__main__':
    unittest.main()
