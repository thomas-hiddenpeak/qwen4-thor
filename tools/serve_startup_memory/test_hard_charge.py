import signal
import unittest

from tools.serve_startup_memory import hard_charge, pool_accounting as pool
from tools.serve_startup_memory.test_pool_accounting import observations


def comparison():
    device = {'runtime': 13030, 'integrated': 1}
    before = dict(high=0, max=0, oom=0, oom_kill=0)
    after = dict(high=0, max=4, oom=1, oom_kill=1)
    control = dict(limits={'memory.max': 128 << 20, 'memory.swap.max': 0,
                           'memory.oom.group': 1}, payload_bytes=pool.PAYLOAD_BYTES,
                   baseline=dict(current_bytes=40 << 20, events=before), events_after=after,
                   exit_code=-signal.SIGKILL, reached_held=False, device=device)
    mode = 'async-retained'
    phases = observations(mode)
    for phase in phases.values():
        for sample in phase['samples']:
            sample['events'] = after.copy()
    return control, dict(mode=mode, device=device.copy(), phases=phases,
                         deltas_from_baseline=pool.summarize(mode, phases))


class HardChargeTest(unittest.TestCase):
    def test_same_limit_rejects_anonymous_but_allows_larger_device_allocation(self):
        result = hard_charge.compare(*comparison())
        self.assertEqual(result['anonymous_oom_kills'], 1)
        self.assertEqual(result['gpu_outcome'], 'gpu_payload_exceeds_memory_max')
        self.assertEqual(result['gpu_written_bytes'], 2 * result['memory_max_bytes'])
        self.assertEqual(result['retained_after_trim_bytes'], 0)

    def test_signal_requires_an_actual_oom_in_the_leaf(self):
        for key in ('max', 'oom', 'oom_kill'):
            with self.subTest(key=key):
                control, row = comparison()
                control['events_after'][key] = 0
                with self.assertRaisesRegex(ValueError, 'anonymous'):
                    hard_charge.compare(control, row)
        for values in ({'exit_code': 1}, {'reached_held': True}):
            control, row = comparison()
            control.update(values)
            with self.assertRaisesRegex(ValueError, 'anonymous'):
                hard_charge.compare(control, row)

    def test_counter_discontinuity_or_other_device_is_rejected(self):
        control, row = comparison()
        for phase in row['phases'].values():
            for sample in phase['samples']:
                sample['events']['oom_kill'] = 0
        with self.assertRaisesRegex(ValueError, 'charge boundary'):
            hard_charge.compare(control, row)
        control, row = comparison()
        row['device']['integrated'] = 0
        with self.assertRaisesRegex(ValueError, 'same device'):
            hard_charge.compare(control, row)

    def test_single_victim_group_walk_must_match_the_group_counter(self):
        before = dict(max=6, oom=1, oom_kill=2, oom_group_kill=1)
        for kills, groups, expected in ((1, 0, True), (1, 1, True), (2, 1, True),
                                        (2, 0, False), (3, 1, False), (2, 2, False)):
            with self.subTest(kills=kills, groups=groups):
                after = dict(max=7, oom=2, oom_kill=2+kills, oom_group_kill=1+groups)
                self.assertEqual(hard_charge.kernel_oom(before, after, -signal.SIGKILL), expected)
                self.assertFalse(hard_charge.kernel_oom(before, after, 0))
        del after['oom_group_kill']
        self.assertFalse(hard_charge.kernel_oom(before, after, -signal.SIGKILL))

    def test_missing_gpu_trim_or_other_service_limit_is_rejected(self):
        control, row = comparison()
        del row['phases']['trimmed']
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            hard_charge.compare(control, row)
        control, row = comparison()
        control['limits']['memory.max'] = 2 << 30
        with self.assertRaisesRegex(ValueError, 'anonymous'):
            hard_charge.compare(control, row)

    def test_kernel_can_charge_the_gpu_allocation_on_another_platform(self):
        control, row = comparison()
        row['phases'] = {'baseline': row['phases']['baseline']}
        row.pop('deltas_from_baseline')
        row.update(exit_code=-signal.SIGKILL, events_after=dict(max=8, oom=2, oom_kill=2))
        result = hard_charge.compare(control, row)
        self.assertEqual(result['gpu_outcome'], 'kernel_oom_before_held')
        self.assertNotIn('gpu_written_bytes', result)
        row['events_after']['oom_kill'] = 1
        with self.assertRaisesRegex(ValueError, 'matching kernel OOM'):
            hard_charge.compare(control, row)

    def test_pool_retention_is_reported_independently_of_memory_max(self):
        control, row = comparison()
        row['phases']['freed']['native']['pool_reserved_bytes'] = 0
        row['deltas_from_baseline'] = pool.summarize(row['mode'], row['phases'])
        result = hard_charge.compare(control, row)
        self.assertEqual(result['retained_after_free_bytes'], 0)
        self.assertEqual(result['gpu_outcome'], 'gpu_payload_exceeds_memory_max')
