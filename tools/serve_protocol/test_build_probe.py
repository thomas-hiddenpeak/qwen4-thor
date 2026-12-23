"""Private CPU probe lifetime and override contracts for direct test runs."""
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tools.serve_protocol import build_probe as probe


class DriverProbeTests(unittest.TestCase):
    def test_explicit_probe_is_never_replaced(self):
        with patch.object(probe, 'build_probe') as build:
            for source, key in probe.PROBE_VARIABLES.items():
                for supplied in ('/explicit/probe', '/missing/probe', ''):
                    with self.subTest(source=source, value=supplied), \
                            patch.dict(os.environ, {key: supplied}, clear=True):
                        self.assertEqual(probe.driver_probe(self, probe.ROOT/source), supplied)
            build.assert_not_called()

    def test_case_owns_only_its_temporary_build(self):
        owner = unittest.TestCase()
        self.addCleanup(owner.doCleanups)
        source = 'tools/serve_custom_tools/test_acceptance.py'
        with patch.dict(os.environ, {'Q4T_CHAT_INPUT_PROBE': '/unrelated'}, clear=True), \
                patch.object(probe, 'build_probe', side_effect=lambda d: Path(d)/'contract_probe') as build:
            binary = probe.driver_probe(owner, probe.ROOT/source)
            build.assert_called_once()
            self.assertTrue(binary.parent.is_dir())
            self.assertEqual(binary.parent.parent, probe.ROOT/'build')
        owner.doCleanups()
        self.assertFalse(binary.parent.exists())

    def test_compiler_failure_propagates_and_cleans_up(self):
        with patch.object(probe, 'build_probe', side_effect=subprocess.CalledProcessError(1, 'compiler')) as build:
            with self.assertRaises(subprocess.CalledProcessError):
                with probe.temporary_probe():
                    self.fail('an unsuccessful build must not supply a probe')
            self.assertFalse(Path(build.call_args.args[0]).exists())

    def test_tokenizer_preflight_never_uses_the_chat_probe(self):
        with patch.object(probe, 'build_probe') as build, self.assertRaises(KeyError):
            probe.driver_probe(self, probe.ROOT/'tools/serve_schema_v2/test_media.py')
        build.assert_not_called()
