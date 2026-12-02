"""Use a successful same-capacity startup to gate later native model launches."""
import copy
from types import SimpleNamespace
import unittest
from unittest import mock

from tools.serve_recovery import controller


MIB = 1024**2
TOTAL = 128 * 1024 * MIB
REQUIRED = 112 * 1024 * MIB


def observation():
    check = dict(state='admitted', estimate_bytes=REQUIRED - 2048 * MIB,
                 headroom_bytes=2048 * MIB, required_bytes=REQUIRED,
                 observed_total_bytes=TOTAL, observed_available_bytes=REQUIRED + 512 * MIB)
    return dict(enabled=True, source='linux_global_mem_available',
                checks=dict(before_allocations=check))


class ObservedFloor(unittest.TestCase):
    def setUp(self):
        self.actor = controller.Controller.__new__(controller.Controller)
        self.actor.profiles = None
        self.actor.settings = dict(profile=dict(startup_memory_headroom_mib=2048),
                                   memory_unknown_seconds=1, critical_memory_mib=1024,
                                   unavailable_seconds=30)
        self.actor.startup_memory_floors = {}
        self.actor.startup_bootstrap_bytes = {}
        self.actor.startup_settle_until = {}
        self.actor.prelaunch_memory = dict(total_bytes=TOTAL,
                                         available_bytes=REQUIRED + 1024 * MIB)
        self.actor.tick = mock.Mock()

    def can_launch(self, available, now, total=TOTAL):
        with mock.patch.object(controller.memory, 'read_for_launch',
                               return_value=dict(total_bytes=total, available_bytes=available)), \
             mock.patch.object(controller.time, 'monotonic', return_value=now):
            return self.actor.launch_memory_ready()

    def test_first_success_prevents_an_underfunded_retry(self):
        self.actor.remember_startup_memory(observation())
        self.assertEqual(self.actor.startup_memory_floors[None], (TOTAL, REQUIRED))
        self.assertEqual(self.actor.startup_bootstrap_bytes[None], 512 * MIB)
        self.assertFalse(self.can_launch(REQUIRED - 1, 10))
        self.assertEqual(self.actor.reason, 'startup_memory_floor')
        self.assertTrue(self.can_launch(REQUIRED + 512 * MIB, 11))

    def test_tight_memory_can_retry_without_weakening_hard_floor(self):
        self.actor.remember_startup_memory(observation())
        self.assertFalse(self.can_launch(REQUIRED, 10))
        self.assertFalse(self.can_launch(REQUIRED + 1, 14))
        self.assertFalse(self.can_launch(REQUIRED - 1, 15))
        self.assertFalse(self.can_launch(REQUIRED, 16))
        self.assertFalse(self.can_launch(REQUIRED, 21))
        self.assertTrue(self.can_launch(REQUIRED, 46))
        self.assertFalse(self.can_launch(REQUIRED - 1, 47))

    def test_capacity_or_board_change_does_not_inherit_the_hint(self):
        self.actor.profiles = SimpleNamespace(launch='primary', prepare_launch=lambda *_: True)
        self.actor.remember_startup_memory(observation())
        self.actor.profiles.launch = 'light'
        self.assertTrue(self.can_launch(REQUIRED - MIB, 10))
        self.actor.profiles.launch = 'primary'
        self.assertTrue(self.can_launch(16 * 1024 * MIB, 11, total=32 * 1024 * MIB))

    def test_unknown_corrupt_or_disabled_observations_cannot_block_launch(self):
        original = observation()
        for key, value in [('required_bytes', REQUIRED + 1), ('headroom_bytes', True),
                           ('observed_total_bytes', TOTAL + 1), ('state', 'disabled')]:
            bad = copy.deepcopy(original)
            bad['checks']['before_allocations'][key] = value
            with self.subTest(key=key):
                self.actor.remember_startup_memory(bad)
                self.assertEqual(self.actor.startup_memory_floors, {})
        for bad in (None, {}, dict(original, enabled=1), dict(original, source='estimate'),
                    dict(original, checks={}), dict(original, checks=[])):
            self.actor.remember_startup_memory(bad)
        self.assertTrue(self.can_launch(REQUIRED - MIB, 10))
        self.assertEqual(self.actor.startup_memory_floors, {})


if __name__ == '__main__':
    unittest.main()
