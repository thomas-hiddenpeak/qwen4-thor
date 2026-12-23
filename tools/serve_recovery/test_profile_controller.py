"""A persisted promotion is a budget reservation, never a RAM reservation."""
import unittest

from tools.serve_recovery import ledger, resource_compat, test_resource_memory as fixtures


class RetainedTests(unittest.TestCase):
    def test_bypass_between_old_hooks_requires_review(self):
        name = 'profile_controller.py'
        parts = resource_compat.hooks(name, True)
        original = ''.join(old for old, _ in parts)
        bypass = original.replace('                return True\n',
                                  '                return bool(pending)\n')
        self.assertNotEqual(original, bypass)
        with self.assertRaises(ValueError):
            resource_compat.apply(bypass.encode(), parts)
        raw = resource_compat.apply(original.encode(), parts)
        self.assertIn(b'self.resource_pressure.last > after', raw)


class HandoffTests(unittest.TestCase):
    def start(self, resource=True):
        self.profiles, self.actor, self.runtime = fixtures.PressureTests().coordinator('light')
        if not resource:
            self.actor.resource_memory = None
        self.pending = dict(target='primary', source='light', source_generation=1,
                            request_id='first')
        self.events = {}
        self.task_denials = 0
        self.tasks = 1
        end = 31 if resource else 30
        for t in range(end + 1):
            self.assertFalse(self.poll(t))
        self.runtime.prepare.assert_called_once_with('primary', 'sustained_memory_recovery', 1)
        self.runtime.ready.return_value = False
        self.runtime.operation = 'prepare'
        self.runtime.error = 'profile_commit_wait'

    def receipt(self):
        self.runtime.ready.return_value = True
        self.runtime.operation = 'idle'
        self.runtime.error = ''
        self.runtime.state['pending'] = self.pending

    def poll(self, t, *, host=True, domain=True, phase='READY', low=False, full=False):
        self.runtime.nanos.return_value = t * ledger.SECOND
        self.actor.phase = phase
        if host is not False:
            self.actor.watchdog.snapshot.return_value = None if host is None else dict(
                state='LOW' if low else 'OPEN', sampled_monotonic=t,
                total_bytes=128 << 30, available_bytes=(1 if low else 120) << 30)
        if self.actor.resource_memory is not None and domain is not False:
            sample = fixtures.observed(t, current=10**9 if full else 1, high=10**9)
            sample['memory_events'].update(self.events)
            sample['pids_events']['max'] = self.task_denials
            sample['memcg']['pids.current'] = self.tasks
            self.actor.resource_memory.snapshot.return_value = None if domain is None else sample
        return self.profiles.switch_ready(self.actor)

    def check_intent(self):
        self.runtime.prepare.assert_called_once()
        self.runtime.confirm.assert_not_called()
        self.assertIs(self.runtime.state['pending'], self.pending)
        self.assertEqual(self.runtime.error, '')
        self.assertEqual(self.actor.reason, 'serving_light')

    def test_short_commit_keeps_streak_but_both_samples_must_postdate_receipt(self):
        for cached in ('host', 'domain'):
            with self.subTest(cached=cached):
                self.start()
                for t in range(32, 36):
                    self.assertFalse(self.poll(t))
                self.receipt()
                self.assertFalse(self.poll(36))
                self.assertFalse(self.poll(37, **{cached: False}))
                self.assertTrue(self.poll(38))
                self.check_intent()

    def test_new_pressure_during_write_or_after_receipt_restarts_both_clocks(self):
        for event in ('high', 'max', 'oom', 'oom_kill', 'oom_group_kill'):
            for during_write in (True, False):
                with self.subTest(event=event, writing=during_write):
                    self.start()
                    if not during_write:
                        self.receipt()
                    self.events[event] = 2
                    self.assertFalse(self.poll(32))
                    if during_write:
                        self.receipt()
                    for t in range(33, 63):
                        self.assertFalse(self.poll(t))
                    self.assertTrue(self.poll(63))
                    self.check_intent()

    def test_task_denials_during_write_and_while_waiting_reuse_one_intent(self):
        self.start()
        self.task_denials = 1
        self.assertFalse(self.poll(32))
        self.receipt()
        for t in range(33, 63):
            self.assertFalse(self.poll(t))
        # Even the last tick before requesting retirement can fail a fork.
        self.task_denials += 1
        for t in range(63, 94):
            self.assertFalse(self.poll(t))
        self.assertTrue(self.poll(94))
        self.check_intent()

    def test_last_task_slot_during_prepare_or_after_receipt(self):
        for during_write in (True, False):
            with self.subTest(during_write=during_write):
                self.start()
                if not during_write:
                    self.receipt()
                self.tasks = 16
                self.assertFalse(self.poll(32))
                if during_write:
                    self.receipt()
                self.assertFalse(self.poll(33))
                self.assertFalse(self.poll(34))
                self.tasks = 15
                # The first usable sample sets the baseline, the next starts
                # a new interval on both clocks.
                for t in range(35, 66):
                    self.assertFalse(self.poll(t))
                self.assertTrue(self.poll(66))
                self.check_intent()

    def test_missing_or_invalid_bound_task_limit_keeps_serving(self):
        for limit in (None, False, '32', 0, -1):
            with self.subTest(limit=limit):
                self.start()
                self.receipt()
                service = self.actor.resource_memory.binding['publication']['record']['policy']['service']
                if limit is None:
                    del service['pids_max']
                else:
                    service['pids_max'] = limit
                for t in range(32, 65):
                    self.assertFalse(self.poll(t))
                self.check_intent()

    def test_unknown_pressure_or_readiness_loss_cannot_retire_light(self):
        for condition in (dict(host=None), dict(domain=None), dict(low=True),
                          dict(full=True), dict(phase='WAIT_DEPENDENCY')):
            with self.subTest(condition=condition):
                self.start()
                self.receipt()
                self.assertFalse(self.poll(32))
                self.assertFalse(self.poll(33, **condition))
                # Missing domain observation resets the counter baseline.
                # The first pair after that reset starts the 30 s interval.
                reset = 'phase' in condition or 'domain' in condition
                due = 65 if reset else 64
                for t in range(34, due):
                    self.assertFalse(self.poll(t))
                self.assertTrue(self.poll(due))
                self.check_intent()

    def test_worker_loss_erases_credit_without_rewriting_intent(self):
        self.start()
        self.runtime.error = 'reader_exit'
        self.assertFalse(self.poll(32))
        self.receipt()
        for t in range(33, 64):
            self.assertFalse(self.poll(t))
        self.assertTrue(self.poll(64))
        self.check_intent()

    def test_host_only_and_replacement_intent_each_need_a_new_observation(self):
        self.start(resource=False)
        self.receipt()
        self.assertFalse(self.poll(31))
        self.assertFalse(self.poll(32, host=False))
        self.pending = dict(self.pending, request_id='second')
        self.receipt()
        self.assertFalse(self.poll(33))
        self.assertTrue(self.poll(34))
        self.check_intent()

    def test_generation_and_confirmation_are_still_distinct_from_drain(self):
        self.start()
        self.pending['source_generation'] = 2
        self.receipt()
        self.assertFalse(self.poll(32))
        self.assertEqual(self.runtime.error, 'profile_state_unavailable')
        self.runtime.confirm.assert_not_called()
        self.profiles.launch = 'primary'
        self.actor.grant['generation'] = 3
        self.receipt()
        self.assertFalse(self.poll(33))
        self.runtime.confirm.assert_called_once_with(3, 'primary')
        self.runtime.prepare.assert_called_once()

    def test_relaunched_light_gets_its_own_residency_and_cooldown(self):
        for key in ('cooldown_seconds', 'minimum_light_seconds'):
            with self.subTest(key=key):
                self.start()
                self.receipt()
                self.runtime.state['configuration'][key] = 320
                self.profiles.started(2)
                self.actor.grant['generation'] = 2
                for t in range(32, 352):
                    self.assertFalse(self.poll(t))
                self.assertTrue(self.poll(352))
                self.check_intent()

    def test_relaunched_light_needs_both_residency_and_recent_recovery(self):
        self.start()
        self.receipt()
        self.profiles.started(2)
        self.actor.grant['generation'] = 2
        for t in range(32, 362):
            self.assertFalse(self.poll(t, low=t == 331))
        self.assertTrue(self.poll(362))
        self.check_intent()
