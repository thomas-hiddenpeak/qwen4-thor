"""The read-only screen can reject prerequisites but can never qualify enforcement."""
import subprocess
import unittest
from unittest.mock import patch

from tools.serve_audit import physical_limit_preflight as audit


def fixture(**updates):
    return dict(dict(library='/test/libnvidia-ml.so.1', symbols=set(audit.LIMITS),
                     toolkit=13040, filesystem='cgroup2', controllers=['memory']), **updates)


class PhysicalLimitTests(unittest.TestCase):
    def test_real_scopes_are_not_an_aggregate_ceiling(self):
        examples = audit.counterexamples()
        self.assertEqual(examples['import_observed_delta_mib_by_client_limit_mib'],
                         {'256': [0, 0, 128, 256, 384, 384], '512': [0]*6})
        self.assertEqual(examples['idle_server_process_bytes'], [47984640]*6)
        self.assertEqual(examples['second_context_debit_bytes'], 156572624)
        self.assertIs(examples['private_driver_leaf_oom'], True)

    def test_system_library_ambiguity_is_unknown(self):
        entry = '  libnvidia-ml.so.1 (libc6,AArch64) => /test/libnvidia-ml.so.1'
        self.assertEqual(audit.nvml_path(entry), '/test/libnvidia-ml.so.1')
        for cache in ('', entry.replace('.so.1', '.so.10'), entry+'\n'+entry.replace('/test/', '/alt/')):
            with self.assertRaises(ValueError):
                audit.nvml_path(cache)

    def test_only_exported_definitions_count(self):
        prefix = ' 1: 00000001 4 FUNC GLOBAL DEFAULT 12 '
        known = [prefix+'nvmlInit_v2', prefix+'nvmlDeviceGetMemoryInfo_v2']
        get, put = audit.LIMITS
        for bad in ('LOCAL DEFAULT 12', 'GLOBAL HIDDEN 12', 'GLOBAL DEFAULT UND'):
            self.assertNotIn(put, audit.exports('\n'.join(known + [
                prefix.replace('GLOBAL DEFAULT 12', bad) + put])))
        result = audit.exports('\n'.join(known + [prefix+get+'@@V1', prefix+put+'@OLD']))
        self.assertIn(get, result)
        self.assertNotIn(put, result)
        with self.assertRaises(ValueError):
            audit.exports(prefix+get)

    def test_platform_scan_only_uses_cache_and_dynamic_symbols(self):
        cache = 'libnvidia-ml.so.1 (libc6,AArch64) => /test/libnvidia-ml.so.1'
        symbols = '\n'.join(' 1: 00000001 4 FUNC GLOBAL DEFAULT 12 ' + s for s in
                            ('nvmlInit_v2', 'nvmlDeviceGetMemoryInfo_v2', *audit.LIMITS))
        local = {'/usr/local/cuda/include/cuda.h': '#define CUDA_VERSION 13040\n',
                 '/proc/self/mountinfo': '38 31 0:29 / /sys/fs/cgroup rw - cgroup2 cgroup2 rw',
                 '/sys/fs/cgroup/cgroup.controllers': 'cpu memory pids'}
        with patch.object(audit, 'capture', side_effect=[cache, symbols]) as capture, \
                patch.object(audit.Path, 'read_text', lambda path: local[str(path)]):
            facts = audit.platform_inputs()
        self.assertEqual(facts['toolkit'], 13040)
        self.assertEqual(facts['filesystem'], 'cgroup2')
        self.assertEqual(facts['controllers'], ['cpu', 'memory', 'pids'])
        self.assertEqual([c.args for c in capture.call_args_list],
                         [('/sbin/ldconfig', '-p'),
                          ('/usr/bin/readelf', '--dyn-syms', '--wide', '/test/libnvidia-ml.so.1')])

    def test_missing_controls_cannot_be_replaced_by_telemetry(self):
        for missing in audit.LIMITS:
            symbols = (set(audit.LIMITS) - {missing}) | {'nvmlDeviceGetMemoryInfo_v2'}
            result = audit.screen(**fixture(symbols=symbols))
            self.assertEqual(result['missing'], [missing])
            self.assertEqual(result['status'], 'PREREQUISITES_MISSING')
        for inputs in (fixture(toolkit=13030), fixture(filesystem='cgroup')):
            self.assertEqual(audit.screen(**inputs)['status'], 'PREREQUISITES_MISSING')

    def test_dmem_and_internal_backend_both_need_real_validation(self):
        for control in (['memory'], ['memory', 'dmem']):
            with patch.object(audit, 'platform_inputs', return_value=fixture(controllers=control)):
                result = audit.report()
            self.assertEqual(result['status'], 'L2_REQUIRED')
            self.assertFalse(result['aggregate_limit_verified'])
            self.assertFalse(result['device_accessed'])

    def test_bad_receipt_shape_is_unknown(self):
        for raw in (b'[]', b'{"artifacts":null}'):
            with patch.object(audit, 'platform_inputs', return_value=fixture()), \
                    patch.object(audit.Path, 'read_bytes', return_value=raw):
                result = audit.report()
            self.assertEqual(result['status'], 'UNKNOWN')
            self.assertEqual(audit.EXIT[result['status']], 3)
            self.assertFalse(result['aggregate_limit_verified'])

    def test_missing_or_unreadable_inputs_never_qualify(self):
        for fn, error in [('platform_inputs', FileNotFoundError()),
                          ('platform_inputs', subprocess.TimeoutExpired('readelf', 5)),
                          ('counterexamples', ValueError('Evidence identity changed'))]:
            with patch.object(audit, 'platform_inputs', return_value=fixture()), \
                    patch.object(audit, fn, side_effect=error):
                result = audit.report()
            self.assertEqual(result['status'], 'UNKNOWN')
            self.assertFalse(result['aggregate_limit_verified'])
            self.assertNotEqual(audit.EXIT[result['status']], 0)
