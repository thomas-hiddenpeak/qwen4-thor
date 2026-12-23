"""Verify that audio fixture generation keeps GStreamer discovery private."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.native_asr.codec_fixtures import fixture_environment


ROOT = Path(__file__).resolve().parents[2]


class CodecFixtureDiscovery(unittest.TestCase):
    def test_private_registry_overrides_frozen_caller_settings(self):
        external = {"GST_REGISTRY_1_0": "/external/registry", "GST_REGISTRY_UPDATE": "no",
                    "GST_PLUGIN_SYSTEM_PATH_1_0": "/external/plugins"}
        directory = Path("/fixture")
        with patch.dict(os.environ, external):
            env = fixture_environment(directory)
            self.assertEqual(env["GST_REGISTRY_1_0"], str(directory / "registry.bin"))
            self.assertEqual(env["GST_REGISTRY_UPDATE"], "yes")
            self.assertEqual(env["GST_PLUGIN_PATH_1_0"], str(directory / "plugins"))
            self.assertEqual(env["GST_PLUGIN_SYSTEM_PATH_1_0"], "")
            self.assertEqual({k: os.environ[k] for k in external}, external)

    @unittest.skipUnless(shutil.which("gst-launch-1.0") and
                         Path("/usr/lib/aarch64-linux-gnu/gstreamer-1.0/libgstvoaacenc.so").is_file(),
                         "requires the Thor CPU fixture codecs")
    def test_version_query_and_aac_encoder_leave_external_registry_untouched(self):
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=build) as temp:
            root = Path(temp)
            empty = root / "caller-plugins"
            empty.mkdir()
            external = root / "caller-registry.bin"
            out = root / "encoded"
            env = dict(os.environ, GST_PLUGIN_PATH_1_0="", GST_PLUGIN_SYSTEM_PATH_1_0=str(empty),
                       GST_REGISTRY_1_0=str(external), GST_REGISTRY_UPDATE="no")
            subprocess.run([sys.executable, "-B", str(ROOT / "tools/native_asr/codec_fixtures.py"),
                            "--only-aac", "--output", str(out)], env=env, check=True,
                           capture_output=True, timeout=45)
            self.assertFalse(external.exists(), "Fixture touched the caller's registry")
            self.assertTrue((out / "registry.bin").is_file())
            report = json.loads((out / "provenance.json").read_bytes())
            self.assertIn("gst-launch-1.0 version", report["gstreamer"])
            for name in ("tone.m4a", "tone.aac"):
                self.assertGreater(report["files"][name]["bytes"], 0)


if __name__ == "__main__":
    unittest.main()
