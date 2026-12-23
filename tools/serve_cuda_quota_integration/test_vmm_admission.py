"""Local supervisor tests without a CUDA context or an MPS server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from tools.serve_cuda_quota_integration import vmm_admission as admission


class LeaseBudgetTests(unittest.TestCase):
    """Independent controllers must agree even without any shared semaphore."""

    def setUp(self):
        build = Path(__file__).resolve().parents[2] / 'build'
        build.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        lock = self.root / 'cpu.lock'
        file = lock.open('w+')
        self.addCleanup(file.close)
        self.fd = file.fileno()
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        file.write(json.dumps(dict(state='held', output=str(self.root))))
        file.flush()
        self.position = file.tell()
        path = patch.object(admission.probe.gpu_exclusive, 'common_lock', return_value=lock)
        path.start()
        self.addCleanup(path.stop)
        self.first = admission.MappingBudget(admission.CHARGE)
        self.other = admission.MappingBudget(admission.CHARGE)

    @contextmanager
    def live_controller(self):
        """Inert child processes. The controller exits before its normal refund."""
        ctx = multiprocessing.get_context('fork')
        parent, child = ctx.Pipe()

        def worker():
            parent.close()
            with admission.MappingBudget(admission.CHARGE)._pair(self.fd) as (children, publish):
                for role in ('owner', 'consumer'):
                    children[role] = subprocess.Popen(['/bin/cat'], stdin=subprocess.PIPE,
                                                      stdout=subprocess.DEVNULL)
                child.send(dict(reservation=publish(),
                                clients={k: dict(pid=v.pid) for k, v in children.items()}))
                if not child.poll(8):
                    raise TimeoutError
                finish = child.recv()
                for proc in children.values():
                    proc.stdin.close()
                    if proc.wait(3) != 0:
                        raise ValueError('inert client failed')
                if finish == 'crash':
                    os._exit(0)

        proc = ctx.Process(target=worker)
        proc.start()
        child.close()
        try:
            self.assertTrue(parent.poll(5))
            row = parent.recv()
            yield dict(lease=self.fd, controller=proc.pid, receipt=row), parent, proc
        finally:
            parent.close()
            proc.join(5)
            if proc.is_alive():
                proc.kill()
                proc.join(3)
            proc.close()

    def test_live_and_unreaped_controller_deny_then_exactly_one_observer_refunds(self):
        with self.live_controller() as (params, pipe, proc), \
                self.first.watch_pair(**params) as first, self.other.watch_pair(**params) as second:
            self.assertFalse(first())
            pipe.send('crash')
            os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
            self.assertFalse(first())
            self.assertEqual(self.other.lease_used(self.fd), admission.CHARGE)
            proc.join(3)
            self.assertEqual(proc.exitcode, 0)
            with ThreadPoolExecutor(max_workers=2) as group:
                released = list(group.map(lambda f: f(), [first, second]))
            self.assertCountEqual(released, [True, False])
            with self.first.pair(lease=self.fd):
                self.assertFalse(first())
                self.assertEqual(self.other.lease_used(self.fd), admission.CHARGE)
        with self.assertRaisesRegex(ValueError, 'inactive'):
            second()

    def test_normal_reap_never_returns_a_second_slot(self):
        with self.live_controller() as (params, pipe, proc), self.first.watch_pair(**params) as reclaim:
            pipe.send('normal')
            proc.join(3)
            self.assertEqual(proc.exitcode, 0)
            self.assertEqual(self.first.lease_used(self.fd), 0)
            self.assertFalse(reclaim())
            with self.assertRaises((ValueError, OSError)):
                with self.other.watch_pair(**params):
                    self.fail('late observer attached')

    def test_changed_mapping_and_wrong_process_family_cannot_be_watched(self):
        with self.live_controller() as (params, pipe, proc):
            original = params['receipt']
            clients = original['clients']
            for wrong in [dict(original, reservation='../invalid'),
                          dict(original, reservation='0' * 32),
                          dict(original, clients=dict(owner=clients['consumer'], consumer=clients['owner'])),
                          dict(original, clients=dict(clients, owner=dict(pid=os.getpid())))]:
                with self.assertRaises(ValueError), self.first.watch_pair(**dict(params, receipt=wrong)):
                    self.fail('wrong reservation')
            pipe.send('normal')

    def test_replaced_slot_and_changed_lease_cannot_refund_credit(self):
        with self.live_controller() as (params, pipe, proc), self.first.watch_pair(**params) as reclaim:
            pipe.send('crash')
            proc.join(3)
            self.assertEqual(proc.exitcode, 0)
            marker = next((self.root / 'vmm-reservations').glob('pair-*'))
            original = self.root / 'old'
            marker.rename(original)
            marker.mkdir(mode=0o700)
            with self.assertRaisesRegex(ValueError, 'slot changed'):
                reclaim()
            self.assertEqual(self.first.lease_used(self.fd), admission.CHARGE)
            os.pwrite(self.fd, b' ', self.position)
            with self.assertRaisesRegex(ValueError, 'lease or limit'):
                reclaim()
            self.assertTrue(marker.is_dir())

    def test_fresh_budget_never_launches_a_second_pair_when_full(self):
        with self.first.pair(lease=self.fd), patch.object(subprocess, 'Popen') as spawn:
            self.assertEqual(self.other.used, 0)
            self.assertEqual(self.other.lease_used(self.fd), admission.CHARGE)
            with self.assertRaises(admission.CapacityError):
                with admission.hold_pair(budget=self.other, image=0, lease=self.fd, scope=None,
                                         enter=[], join=0, private={}, receipt={}, out=None):
                    self.fail('unexpected second launch')
            spawn.assert_not_called()
        with self.other.pair(lease=self.fd):
            self.assertEqual(self.first.lease_used(self.fd), admission.CHARGE)
        self.assertEqual(self.first.lease_used(self.fd), 0)
        self.assertEqual(os.lseek(self.fd, 0, os.SEEK_CUR), self.position)
        admission.probe.check_lease(self.fd)

    def test_independent_creators_race_for_two_slots(self):
        barrier = threading.Barrier(8, timeout=8)

        def borrow(_):
            budget = admission.MappingBudget(3 * admission.CHARGE - 1)
            barrier.wait()
            try:
                with budget.pair(lease=self.fd):
                    barrier.wait()
                    return 1
            except admission.CapacityError:
                barrier.wait()
                return 0

        with ThreadPoolExecutor(max_workers=8) as group:
            self.assertEqual(sum(group.map(borrow, range(8))), 2)

    def test_controller_exit_cannot_reset_global_credit(self):
        pid = os.fork()
        if not pid:
            try:
                with self.first.pair(lease=self.fd):
                    os._exit(0)
            finally:
                os._exit(1)
        self.assertEqual(os.waitpid(pid, 0)[1], 0)
        with self.assertRaises(admission.CapacityError), self.other.pair(lease=self.fd):
            self.fail('leaked reservation was refunded')
        self.assertEqual(self.other.lease_used(self.fd), admission.CHARGE)
        self.assertEqual(self.other.used, 0)

    def test_failed_reap_blocks_an_independent_controller(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            with self.first.pair(lease=self.fd) as children:
                child = children['consumer'] = Mock()
                child.wait.side_effect = subprocess.TimeoutExpired('consumer', 5)
        with self.assertRaises(admission.CapacityError), self.other.pair(lease=self.fd):
            self.fail('unfinished cleanup returned credit')

    def test_wrong_limit_and_missing_policy_never_start_a_new_ledger(self):
        self.assertEqual(self.first.lease_used(self.fd), 0)
        different = admission.MappingBudget(admission.CHARGE * 2)
        with self.assertRaisesRegex(ValueError, 'lease or limit'), different.pair(lease=self.fd):
            self.fail('controller increased the agreed limit')
        ledger = self.root / 'vmm-reservations'
        next(ledger.glob('policy-*')).rmdir()
        with self.assertRaisesRegex(ValueError, 'lease or limit'), self.other.pair(lease=self.fd):
            self.fail('missing policy accepted')
        self.assertEqual(self.other.used, 0)

    def test_symlink_busy_directory_and_changed_lease_deny_before_launch(self):
        link = self.root / 'vmm-reservations'
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError), self.first.pair(lease=self.fd):
            self.fail('followed a symlink')
        link.unlink()
        directory = os.open(self.root, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            with patch.object(admission.time, 'monotonic', side_effect=[0, 2]):
                with self.assertRaisesRegex(admission.CapacityError, 'busy'), self.first.pair(lease=self.fd):
                    self.fail('ledger wait was not bounded')
        finally:
            os.close(directory)
        self.assertEqual(self.first.lease_used(self.fd), 0)
        os.pwrite(self.fd, b' ', self.position)
        with self.assertRaisesRegex(ValueError, 'lease or limit'), self.other.pair(lease=self.fd):
            self.fail('accepted a different lease stamp')
        self.assertEqual(self.first.used, 0)


class BudgetTests(unittest.TestCase):
    def test_pair_requires_both_ends_before_launch(self):
        for limit in (-1, 0, True, 1.5, None, admission.CHARGE << 32):
            with self.assertRaises(ValueError):
                admission.MappingBudget(limit)
        budget = admission.MappingBudget(admission.CHARGE - 1)
        with patch.object(admission.probe, 'check_lease'), patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaises(admission.CapacityError):
                with admission.hold_pair(budget=budget, image=0, lease=0, scope=None,
                                         enter=[], join=0, private={}, receipt={}, out=None):
                    self.fail('unexpected launch')
            spawn.assert_not_called()
        self.assertEqual(budget.used, 0)

    def test_racing_pairs_cannot_spend_the_same_credit(self):
        budget = admission.MappingBudget(2 * admission.CHARGE)
        barrier = threading.Barrier(8, timeout=8)

        def borrow(_):
            barrier.wait()
            try:
                with budget.pair():
                    barrier.wait()
                    return True
            except admission.CapacityError:
                barrier.wait()
                return False

        with ThreadPoolExecutor(max_workers=8) as group:
            self.assertEqual(sum(group.map(borrow, range(8))), 2)
        self.assertEqual(budget.used, 0)
        with budget.pair():
            self.assertEqual(budget.used, admission.CHARGE)

    def run_peer(self, function, action):
        ctx = multiprocessing.get_context('fork')
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=function, args=(child,))
        proc.start()
        child.close()
        try:
            with parent:
                action(parent)
            proc.join(5)
            self.assertEqual(proc.exitcode, 0)
        finally:
            if proc.is_alive():
                proc.kill()
                proc.join(5)
            proc.close()

    def test_two_supervisors_contend_and_reuse_after_peer_reaps(self):
        unit = admission.CHARGE
        budget = admission.MappingBudget(3 * unit - 1)

        def peer(pipe):
            self.assertTrue(pipe.poll(5))
            self.assertEqual(pipe.recv(), 'start')
            with budget.pair():
                with self.assertRaises(admission.CapacityError), budget.pair():
                    self.fail('forked controller double spent')
                pipe.send(budget.used)
                self.assertTrue(pipe.poll(5))
                self.assertEqual(pipe.recv(), 'release')
            pipe.send(budget.used)

        def control(pipe):
            with budget.pair():
                pipe.send('start')
                self.assertTrue(pipe.poll(5))
                self.assertEqual(pipe.recv(), 2 * unit)
                with self.assertRaises(admission.CapacityError), budget.pair():
                    self.fail('parent double spent')
                pipe.send('release')
                self.assertTrue(pipe.poll(5))
                self.assertEqual(pipe.recv(), unit)
                with budget.pair():
                    self.assertEqual(budget.used, 2 * unit)

        self.run_peer(peer, control)
        self.assertEqual(budget.used, 0)

    def test_abrupt_supervisor_exit_does_not_refund(self):
        budget = admission.MappingBudget(admission.CHARGE)

        def exit_while_holding(_):
            with budget.pair():
                os._exit(0)

        self.run_peer(exit_while_holding, lambda _: None)
        self.assertEqual(budget.used, admission.CHARGE)
        with self.assertRaises(admission.CapacityError), budget.pair():
            self.fail('uncertain process death returned capacity')

    def test_inherited_context_cannot_reap_or_refund_its_parent(self):
        budget = admission.MappingBudget(admission.CHARGE)
        holding = budget.pair()
        child = Mock()
        child.poll.return_value = None

        def finish_copy(_):
            holding.__exit__(None, None, None)
            child.poll.assert_not_called()
            child.wait.assert_not_called()

        with holding as children:
            children['owner'] = child
            self.run_peer(finish_copy, lambda _: None)
            self.assertEqual(budget.used, admission.CHARGE)
        child.kill.assert_called_once()
        self.assertEqual(budget.used, 0)

    def test_exec_closes_counter_and_snapshot_does_not_grant_credit(self):
        budget = admission.MappingBudget(17 * admission.CHARGE)
        self.assertEqual(budget.used, 0)  # fdinfo uses hexadecimal.
        self.assertFalse(os.get_inheritable(budget._fd))
        with budget.pair(), patch.object(Path, 'read_text', return_value=''):
            with self.assertRaisesRegex(ValueError, 'missing mapping count'):
                _ = budget.used
            with budget.pair():
                code = 'import sys,os; assert not os.path.exists(sys.argv[1])'
                subprocess.run([sys.executable, '-IB', '-c', code,
                                f'/proc/self/fd/{budget._fd}'],
                               close_fds=False, check=True, timeout=5)
        self.assertEqual(budget.used, 0)

    def test_partial_launch_is_reaped_before_reuse(self):
        budget = admission.MappingBudget(admission.CHARGE)
        with self.assertRaisesRegex(ValueError, 'second launch'):
            with budget.pair() as children:
                proc = subprocess.Popen([sys.executable, '-IB', '-c', 'import time; time.sleep(15)'])
                children['owner'] = proc
                raise ValueError('second launch')
        self.assertIsNotNone(proc.returncode)
        self.assertEqual(budget.used, 0)

    def test_failed_reap_keeps_credit_and_still_checks_other_endpoint(self):
        budget = admission.MappingBudget(admission.CHARGE)
        stalled, other = Mock(), Mock()
        stalled.poll.return_value = other.poll.return_value = None
        stalled.wait.side_effect = subprocess.TimeoutExpired('consumer', 5)
        with self.assertRaises(subprocess.TimeoutExpired):
            with budget.pair() as children:
                children.update(owner=other, consumer=stalled)
        other.kill.assert_called_once()
        other.wait.assert_called_once_with(timeout=5)
        self.assertEqual(budget.used, admission.CHARGE)
        with self.assertRaises(admission.CapacityError):
            with budget.pair():
                self.fail('uncertain cleanup released credit')

    def test_unrecognized_executable_never_runs(self):
        with self.assertRaisesRegex(ValueError, 'unknown import helper'):
            with admission.pinned_probe('/bin/true', '0' * 64):
                self.fail('unverified image')
        path = Path('/bin/true')
        data = path.read_bytes()
        with admission.pinned_probe(path, hashlib.sha256(data).hexdigest()) as fd:
            self.assertEqual(os.pread(fd, len(data), 0), data)
            with self.assertRaises(PermissionError):
                os.pwrite(fd, b'X', 0)
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_wrong_identity_size_and_missing_charge_are_rejected(self):
        ready = 'ready 14 1 111862832'
        sample = 'mapped 16777216 111862832 95085616'
        admission.check_mapping('consumer', 14, ready, sample)
        for wrong, report in ((ready.replace('14 ', '17 '), sample),
                              (ready.replace(' 1 ', ' 0 '), sample),
                              (ready, sample.replace('16777216', '8388608')),
                              (ready, sample.replace('95085616', '111862832')),
                              (ready, sample.replace('111862832', '111862831'))):
            with self.assertRaises(ValueError):
                admission.check_mapping('consumer', 14, wrong, report)

    def test_both_joins_precede_membership_and_release(self):
        events = []
        pair = dict(owner=Mock(pid=17), consumer=Mock(pid=24))
        rows = {name: {} for name in pair}

        def ready(proc):
            events.append(proc.pid)
            return f'ready {proc.pid} {int(proc.pid == 24)} 111862832'

        def grant(data):
            events.append(data)
            return len(data)

        for proc in pair.values():
            proc.stdin.write.side_effect = grant
        with patch.object(admission.probe, 'line_from', ready), \
                patch.object(os.path, 'samefile', return_value=True), \
                patch.object(admission.service, 'require_members') as joined:
            joined.side_effect = lambda _, pids: events.append(pids)
            admission.start_transfer(None, 91, pair, rows)
            self.assertEqual(events, [17, 24, [17, 24], b'G', b'G'])
            events.clear()
            joined.side_effect = ValueError('wrong group')
            with self.assertRaisesRegex(ValueError, 'wrong group'):
                admission.start_transfer(None, 91, pair, rows)
            self.assertEqual(events, [17, 24])

    def test_insufficient_credit_or_changed_image_blocks_both_clients(self):
        pair = dict(owner=Mock(pid=17), consumer=Mock(pid=24))
        for credit, same in [(100, True), (111862832, False)]:
            with patch.object(admission.probe, 'line_from', side_effect=[
                    'ready 17 0 111862832', f'ready 24 1 {credit}']), \
                    patch.object(os.path, 'samefile', return_value=same), \
                    self.assertRaises(ValueError):
                admission.start_transfer(None, 91, pair, {k: {} for k in pair})
            for child in pair.values():
                child.stdin.write.assert_not_called()
