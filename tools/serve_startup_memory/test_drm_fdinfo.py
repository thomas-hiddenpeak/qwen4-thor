"""CPU checks for the bounded DRM fdinfo observation."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

from tools.serve_startup_memory import drm_fdinfo as probe


class DrmFdinfo(unittest.TestCase):
    def test_requested_and_resident_fields_are_kept_separate(self):
        raw = ('drm-driver:\tnvidia\ndrm-client-id: 17\ndrm-pdev: 0001:01:00.0\n'
               'drm-total-memory: 2 MiB\ndrm-resident-memory: 1024 KiB\n'
               'drm-shared-memory: 9\ndrm-total-cycles-graphics: 17\n'
               'drm-client-name: private client string\n')
        result = probe.memory_fields(raw)
        self.assertEqual(result['identity'], {'drm-driver': 'nvidia', 'drm-client-id': '17',
                                               'drm-pdev': '0001:01:00.0'})
        self.assertEqual(result['memory_bytes'], {'drm-total-memory': 2 * 1024**2,
            'drm-resident-memory': 1024**2, 'drm-shared-memory': 9})

    def test_absence_is_distinct_from_a_measured_zero(self):
        self.assertEqual(probe.memory_fields('pos: 0\nflags: 0100000')['memory_bytes'], {})
        self.assertEqual(probe.memory_fields('drm-resident-memory: 0 KiB')['memory_bytes'],
                         {'drm-resident-memory': 0})

    def test_unknown_units_and_conflicting_duplicate_records_are_rejected(self):
        for raw in ('drm-total-memory: 1 MB', 'drm-resident-vram: -2 KiB',
                    'drm-total-vram: 1\ndrm-total-vram: 2',
                    'drm-total-vram: 18446744073709551616',
                    'drm-client-id: unknown'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                probe.memory_fields(raw)

    def test_device_selection_excludes_regular_paths(self):
        for name in ('/dev/nvidia0','/dev/nvidiactl','/dev/dri/renderD128','/dev/nvgpu/igpu0/ctrl'):
            self.assertEqual(probe.gpu_node(name), name)
        for name in ('/tmp/nvidia0','/dev/null','socket:[123]','/dev/nvidia0.log',
                     '/dev/nvhost-ctrl-isp', '/dev/nvhost-ctrl-pva0'):
            self.assertIsNone(probe.gpu_node(name))

    def test_identity_is_bound_to_a_real_child_and_an_absent_counter_stays_unknown(self):
        proc = subprocess.Popen([sys.executable, '-IB', '-c',
                                 'import sys; print("ready", flush=True); sys.stdin.read()'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            self.assertEqual(proc.stdout.readline(), b'ready\n')
            root = Path('/proc') / str(proc.pid)
            ticks = int((root / 'stat').read_text().rsplit(')', 1)[1].split()[19])
            result = probe.sample(proc.pid, os.getpid(), ticks, Path(sys.executable))
            self.assertTrue(result['scan_complete'])
            self.assertEqual(result['status'], 'no_matching_gpu_descriptor_observed')
            self.assertEqual(result['records'], [])
            with mock.patch.object(probe, 'MAX_DESCRIPTORS', 0):
                partial = probe.sample(proc.pid, os.getpid(), ticks, Path(sys.executable))
                self.assertTrue(partial['enumeration_capped'])
                self.assertEqual(partial['status'], 'incomplete_observation')
            for parent, birth, entry in ((1,ticks,sys.executable), (os.getpid(),ticks+1,sys.executable),
                                          (os.getpid(),ticks,'/bin/false')):
                with self.subTest(parent=parent, birth=birth), self.assertRaises(ValueError):
                    probe.sample(proc.pid, parent, birth, Path(entry))
        finally:
            proc.communicate(timeout=3)
