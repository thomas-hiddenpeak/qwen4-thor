"""Adaptive profiles must earn the recovery interval on both sample clocks."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from tools.serve_recovery import ledger, resource_client, resource_compat
from tools.serve_recovery import test_resource_memory as fixtures


class RecoveryTests(unittest.TestCase):
    def proposal(self, change, selected='light'):
        profiles, actor, selection = fixtures.PressureTests().coordinator(selected)
        for second in range(66):
            selection.nanos.return_value = second * ledger.SECOND
            host = dict(state='OPEN', sampled_monotonic=second,
                        total_bytes=128 << 30, available_bytes=120 << 30)
            sample = fixtures.observed(second, current=1, high=10**9)
            change(second, host, sample)
            actor.watchdog.snapshot.return_value = host
            actor.resource_memory.snapshot.return_value = sample
            self.assertFalse(profiles.switch_ready(actor))
            selection.confirm.assert_not_called()
            if selection.prepare.called:
                selection.prepare.assert_called_once_with(
                    'primary', 'sustained_memory_recovery', 1)
                return second
        return None

    def test_hard_events_restart_only_the_recovery_interval(self):
        for key in ('max', 'oom', 'oom_kill', 'oom_group_kill'):
            def change(second, host, sample):
                sample['memory_events'][key] = 7 + int(second >= 31)
            with self.subTest(key=key):
                self.assertEqual(self.proposal(change), 62)
                self.assertIsNone(self.proposal(change, 'primary'))

    def test_counters_do_not_need_to_start_at_zero(self):
        def history(second, host, sample):
            sample['memory_events'].update(max=32, oom=7, oom_kill=4)
            sample['pids_events']['max'] = 9
        self.assertEqual(self.proposal(history), 31)

    def test_task_denials_only_interrupt_promotion(self):
        def denial(second, host, sample):
            sample['pids_events']['max'] = 4 + int(second >= 31)

        def repeated(second, host, sample):
            sample['pids_events']['max'] = second

        def reset(second, host, sample):
            sample['pids_events']['max'] = int(second < 31)

        self.assertEqual(self.proposal(denial), 62)
        self.assertEqual(self.proposal(reset), 62)
        self.assertIsNone(self.proposal(repeated))
        self.assertIsNone(self.proposal(repeated, 'primary'))

    def test_task_ceiling_without_denials_blocks_only_promotion(self):
        def tasks(count):
            def change(second, host, sample):
                sample['memcg']['pids.current'] = count
            return change

        self.assertEqual(self.proposal(tasks(15)), 31)
        for count in (0, 16, 17):
            with self.subTest(count=count):
                self.assertIsNone(self.proposal(tasks(count)))
                self.assertIsNone(self.proposal(tasks(count), 'primary'))

    def test_task_saturation_does_not_mask_primary_memory_pressure(self):
        profiles, actor, runtime = fixtures.PressureTests().coordinator('primary')
        for second in range(3):
            runtime.nanos.return_value = second * ledger.SECOND
            actor.watchdog.snapshot.return_value = dict(
                state='OPEN', sampled_monotonic=second,
                total_bytes=128 << 30, available_bytes=120 << 30)
            sample = fixtures.observed(second)
            sample['memcg']['pids.current'] = 16
            actor.resource_memory.snapshot.return_value = sample
            self.assertFalse(profiles.switch_ready(actor))
        runtime.prepare.assert_called_once_with('light', 'sustained_memory_pressure', 1)

    def test_neither_clock_can_substitute_for_the_other(self):
        for cached in ('host', 'domain'):
            def change(second, host, sample):
                if second == 31:
                    if cached == 'host':
                        host['sampled_monotonic'] = 30
                    else:
                        sample['sampled_monotonic_ns'] = 30 * ledger.SECOND
            with self.subTest(clock=cached):
                self.assertEqual(self.proposal(change), 32)

    def test_reset_or_disappearing_counter_cannot_earn_clear_time(self):
        def rollback(second, host, sample):
            sample['memory_events']['oom'] = int(second < 31)

        def removed(second, host, sample):
            if second < 31:
                sample['memory_events']['oom_group_kill'] = 0

        for change in (rollback, removed):
            self.assertEqual(self.proposal(change), 62)

    def test_missing_or_stale_sample_erases_local_recovery_time(self):
        for gap in (None, fixtures.observed(0), fixtures.observed(34)):
            reader = resource_client.ReclaimPressure()
            for second in range(32):
                reader.observe(fixtures.observed(second, current=1),
                               second * ledger.SECOND, 2, 1)
            self.assertTrue(reader.recovered(30))
            reader.observe(gap, 32 * ledger.SECOND, 2, 1)
            self.assertFalse(reader.recovered(30))
            self.assertFalse(reader.clear)


class CompatibilityTests(unittest.TestCase):
    def test_current_and_retained_readers_require_their_own_hooks(self):
        previous = resource_compat.HIGH_ONLY_SHA256
        build = Path.cwd() / 'build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as path:
            root = Path(path)
            source = root / resource_compat.PREFIX
            source.mkdir(parents=True)
            for client in (False, previous, True):
                raw = resource_compat.client_source(client)
                if client == previous:
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), previous)
                reader = source / 'resource_client.py'
                reader.write_bytes(raw)
                self.assertEqual(resource_compat.client_variant(root), client)
                for hook in (False, previous, True):
                    for name in resource_compat.PATCHES:
                        parts = resource_compat.hooks(name, hook)
                        (source / name).write_text('\n'.join(new for _, new in parts))
                    with self.subTest(client=client, hook=hook):
                        self.assertEqual(resource_compat.aware(root), hook == client)
                reader.write_bytes(raw + b'\n')
                self.assertFalse(resource_compat.aware(root))
