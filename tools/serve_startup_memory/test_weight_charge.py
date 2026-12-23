import copy
import signal
import unittest

from tools.serve_startup_memory import weight_charge as charge


def observations():
    cases = []
    for i, (mode, mib) in enumerate(charge.CASES):
        size = mib << 20
        events = dict(max=9, oom=3, oom_kill=4, oom_group_kill=2)
        row = dict(mode=mode, size_bytes=size, pid=23+i, limits=dict(charge.LIMITS),
                   device=dict(integrated=1, concurrent_managed_access=1),
                   phases={}, events_after=dict(events))
        for j, (name,touch) in enumerate(charge.PHASES.items()):
            if mode == 'weight-cpu' and mib == 256 and name == 'uploaded':
                row.update(missing_phase=name, exit_code=-signal.SIGKILL,
                           events_after=dict(max=16, oom=4, oom_kill=6, oom_group_kill=3))
                break
            samples = [dict(monotonic_ns=1+2*j+n, current_bytes=64 << 20,
                            rss_bytes=24 << 20, events=dict(events)) for n in range(2)]
            row['phases'][name] = dict(native=dict(kind=mode, phase=name, touch=touch, bytes=size,
                cuda_free_bytes=8 << 30, cuda_total_bytes=16 << 30), samples=samples)
        else:
            row.update(exit_code=0,result=dict(bytes=size, chunk_bytes=4 << 20,
                       verified_words=size//4, mismatches=0, released=True))
        cases.append(row)
    return cases


class WeightChargeTest(unittest.TestCase):
    def test_distinguishes_kernel_stop_from_complete_gpu_read(self):
        result = charge.compare(observations())
        self.assertEqual([r['outcome'] for r in result],
                         ['gpu_verified_and_released']*3 + ['kernel_oom_before_uploaded'])
        self.assertEqual(result[-1]['oom_kill_delta'], 2)

    def test_signal_without_kernel_counters_cannot_prove_enforcement(self):
        for code, kills in ((1, 6), (-signal.SIGKILL, 4)):
            rows = observations()
            rows[-1]['exit_code'] = code
            rows[-1]['events_after']['oom_kill'] = kills
            with self.assertRaisesRegex(ValueError, 'kernel OOM'):
                charge.compare(rows)

    def test_requires_both_upload_routes_and_same_bounded_leaf(self):
        for change in (lambda r: r.reverse(),
                       lambda r: r[1].update(pid=r[0]['pid']),
                       lambda r: r[0]['limits'].update({'memory.max': 512 << 20}),
                       lambda r: r[-1]['device'].update(integrated=0)):
            rows = observations()
            change(rows)
            with self.assertRaises(ValueError):
                charge.compare(rows)

    def test_gpu_validation_and_two_external_samples_are_required(self):
        for change in (lambda r: r['result'].update(verified_words=1),
                       lambda r: r['result'].update(mismatches=1),
                       lambda r: r['phases']['uploaded']['samples'].pop(),
                       lambda r: r['phases']['uploaded']['native'].update(kind='pageable'),
                       lambda r: r['phases'].pop('verified'),
                       lambda r: r['events_after'].update(oom=6)):
            rows = observations()
            change(rows[1])
            with self.assertRaises(ValueError):
                charge.compare(rows)

    def test_late_oom_preserves_the_completed_upload_checkpoint(self):
        rows = observations()
        row = rows[-1]
        for name in ('uploaded','verified'):
            row['phases'][name] = copy.deepcopy(rows[1]['phases'][name])
            row['phases'][name]['native']['kind'] = 'weight-cpu'
        row['missing_phase'] = 'freed'
        self.assertEqual(charge.compare(rows)[-1]['outcome'], 'kernel_oom_before_freed')
