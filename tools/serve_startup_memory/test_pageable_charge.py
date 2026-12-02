import ctypes
import mmap
import signal
import unittest
from pathlib import Path

from tools.serve_startup_memory import pageable_charge as charge


MIB = 1 << 20


def observation(mib, pid, killed=False):
    size = mib*MIB
    events = dict(max=0, oom=0, oom_kill=0, oom_group_kill=0)
    phases = {}
    for index, (phase, marker) in enumerate(charge.PHASES.items()):
        if killed and phase == 'host':
            break
        live = phase in ('host', 'transformed', 'verified')
        # An independently completed large payload can falsify enforcement.
        current = 24*MIB + (min(size, 40*MIB) if live else 0)
        resident = size if live else 0
        mapping = {'Size': size, 'Rss': resident, 'Anonymous': resident, 'Swap': 0}
        samples = [dict(current_bytes=current, anon_bytes=current-4*MIB, events=events.copy(),
                        monotonic_ns=2*index+n+1, mapping=mapping.copy() if phase != 'freed' else None)
                   for n in range(2)]
        phases[phase] = dict(samples=samples, native=dict(
            kind='pageable', phase=phase, touch=marker, bytes=size))
    value = dict(size_bytes=size, pid=pid, limits={'memory.max': 128*MIB, 'memory.oom.group': 1,
                 'memory.swap.max': 0}, device=dict(integrated=1, pageable_memory_access=1),
                 phases=phases, exit_code=0, events_after=events)
    if killed:
        value.update(exit_code=-signal.SIGKILL, missing_phase='host',
                     events_after=dict(max=4, oom=1, oom_kill=2, oom_group_kill=1))
    else:
        value['result'] = dict(passed=True, bytes=size, allocations=1, releases=1,
                               verified_words=size//4)
    return value


class PageableChargeTest(unittest.TestCase):
    def test_gpu_checkpoint_is_distinct_from_native_device_properties(self):
        self.assertTrue({'device', 'result', 'mapping'}.isdisjoint(charge.PHASES))
        require_phase = next(k for k, value in charge.PHASES.items()
                             if value == 'gpu_transform_synchronized')
        properties = dict(driver=13020, runtime=13030, major=11, minor=0,
                          integrated=1, pageable_memory_access=1, concurrent_managed_access=1)
        with self.assertRaisesRegex(ValueError, 'wrong pageable probe'):
            charge.check_phase(properties, require_phase, 32*MIB)
        measurement = dict(kind='pageable', phase=require_phase,
                           touch='gpu_transform_synchronized', bytes=32*MIB)
        charge.check_phase(measurement, require_phase, 32*MIB)

    def test_small_verified_and_large_kernel_oom(self):
        result = charge.compare(observation(32, 20), observation(256, 21, True))
        self.assertEqual(result['large_outcome'], 'kernel_oom_before_host')
        self.assertEqual(result['small_verified_bytes'], 32*MIB)
        self.assertFalse(result['total_service_hard_limit_proved'])

    def test_completed_large_mapping_is_a_distinct_observation(self):
        result = charge.compare(observation(32, 20), observation(256, 21))
        self.assertEqual(result['large_outcome'], 'large_mapping_completed')

    def test_other_exit_is_not_kernel_enforcement(self):
        for code, kills in ((1, 2), (-signal.SIGKILL, 0)):
            with self.subTest(code=code, kills=kills):
                r = observation(256, 21, True)
                r['exit_code'] = code
                r['events_after']['oom_kill'] = kills
                with self.assertRaisesRegex(ValueError, 'kernel OOM'):
                    charge.compare(observation(32, 20), r)

    def test_nongpu_or_mismatched_leaf_is_rejected(self):
        for field, key, value in [('limits', 'memory.max', 256*MIB),
                                  ('device', 'pageable_memory_access', 0)]:
            r = observation(256, 21, True)
            r[field][key] = value
            with self.assertRaisesRegex(ValueError, 'identity differ'):
                charge.compare(observation(32, 20), r)

    def test_missing_residency_before_cpu_readback_is_rejected(self):
        r = observation(32, 20)
        r['phases']['transformed']['samples'][0]['mapping']['Rss'] -= 4096
        with self.assertRaisesRegex(ValueError, 'wholly resident'):
            charge.compare(r, observation(256, 21, True))

    def test_partial_cpu_verification_or_missed_phase_is_rejected(self):
        r = observation(32, 20)
        r['result']['verified_words'] = 2
        with self.assertRaisesRegex(ValueError, 'readback'):
            charge.compare(r, observation(256, 21, True))
        del r['phases']['transformed']
        with self.assertRaisesRegex(ValueError, 'checkpoint'):
            charge.compare(r, observation(256, 21, True))

    def test_kernel_times_establish_phase_order(self):
        r = observation(32, 20)
        r['phases'] = dict(reversed(r['phases'].items()))
        self.assertEqual(charge.compare(r, observation(256, 21, True))['small_verified_bytes'], 32*MIB)
        r['phases']['transformed']['samples'][0]['monotonic_ns'] = 1
        with self.assertRaisesRegex(ValueError, 'time or charge'):
            charge.compare(r, observation(256, 21, True))

    def test_smaps_rejects_duplicates_and_incomplete_counters(self):
        header = '12000-13000 rw-p 00000000 00:00 0\n'
        values = 'Size: 4 kB\nRss: 4 kB\nAnonymous: 4 kB\nSwap: 0 kB\n'
        self.assertEqual(charge.mapping(header+values, 0x12000, 4096)['Rss'], 4096)
        second = '13000-14000 rw-p 00000000 00:00 0\n'
        self.assertEqual(charge.mapping(header+values+second+values, 0x12000, 8192)['Size'], 8192)
        for bad in (header+values+header+values, header+'Size: 4 kB\n',
                    header+values.replace('Swap: 0 kB', 'Swap: 0 MB'),
                    header.replace('00:00 0', '01:12 3 /file')+values):
            with self.assertRaises(ValueError):
                charge.mapping(bad, 0x12000, 4096)

    def test_guarded_linux_mapping_faults_in_and_releases(self):
        smaps = Path('/proc/self/smaps')
        def read(address):
            return charge.mapping(smaps.read_bytes().decode('ascii', errors='surrogateescape'), address, MIB)
        page = mmap.PAGESIZE
        with mmap.mmap(-1, MIB+2*page, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS,
                       prot=mmap.PROT_READ | mmap.PROT_WRITE) as region:
            base = ctypes.addressof(ctypes.c_char.from_buffer(region))
            address = base+page
            libc = ctypes.CDLL(None, use_errno=True)
            for guard in (base, address+MIB):
                self.assertEqual(libc.mprotect(ctypes.c_void_p(guard), ctypes.c_size_t(page), 0), 0)
            self.assertEqual(read(address), {'Size': MIB, 'Rss': 0, 'Anonymous': 0, 'Swap': 0})
            region[page:page+MIB] = b'X' * MIB
            self.assertEqual(read(address), {'Size': MIB, 'Rss': MIB, 'Anonymous': MIB, 'Swap': 0})
        self.assertIsNone(read(address))
