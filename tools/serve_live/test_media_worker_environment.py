"""Exercise the actual launch and digest-pinned exec of both audio media workers."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
VARIABLES = ('GST_PLUGIN_PATH_1_0', 'GST_PLUGIN_SYSTEM_PATH_1_0',
             'GST_REGISTRY_1_0', 'GST_REGISTRY_UPDATE')


class MediaWorkerEnvironmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = ROOT / 'build'
        build.mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=build)
        cls.addClassCleanup(work.cleanup)
        directory = Path(work.name)
        cls.fixture = directory / 'environment-probe'
        compiler = os.environ.get('CXX') or shutil.which('g++-14') or 'c++'
        subprocess.run([
            compiler, '-std=c++23', '-Wall', '-Wextra', '-Werror', '-O1',
            '-Iinclude', '-Isrc/server', 'tests/live_media_environment_fixture.cpp',
            'src/server/live_media_process.cpp', 'src/service/live_worker_exec.cpp',
            'src/trace/sha256.cpp', '-Wl,--wrap=waitpid', '-o', cls.fixture,
        ], cwd=ROOT, check=True, timeout=120)
        cls.digest = hashlib.sha256(cls.fixture.read_bytes()).hexdigest()
        for name in ('q4t-live-webrtc', 'q4t-sip-media'):
            (directory / name).hardlink_to(cls.fixture)

    def check_both(self, supplied, expected):
        environment = {k: v for k, v in os.environ.items() if k not in VARIABLES}
        environment.update(supplied, Q4T_TEST_PRIVATE='parent-only')
        for protocol in ('webrtc', 'sip'):
            with self.subTest(protocol=protocol):
                result = subprocess.run([self.fixture, protocol, self.digest],
                                        env=environment, check=True, text=True,
                                        capture_output=True, timeout=8)
                self.assertEqual(result.stdout.splitlines(), [*expected, 'filtered'])

    def test_media_policy_reaches_both_workers(self):
        settings = ('/fixture/plugins', '/fixture/system', '/fixture/registry', 'no')
        self.check_both(dict(zip(VARIABLES, settings, strict=True)), settings)

    def test_empty_system_search_disables_default_discovery(self):
        self.check_both({'GST_PLUGIN_SYSTEM_PATH_1_0': '', 'GST_REGISTRY_UPDATE': 'no'},
                        ('<unset>', '', '<unset>', 'no'))

    def test_unconfigured_workers_keep_default_discovery(self):
        self.check_both({}, ('<unset>',) * 4)

    def test_parent_gpu_selection_does_not_reach_cpu_media(self):
        self.check_both({'CUDA_VISIBLE_DEVICES': '0',
                         'CUDA_MPS_PIPE_DIRECTORY': '/fixture/private'},
                        ('<unset>',) * 4)

    def test_retirement_preserves_capacity_and_other_children(self):
        for mode in ('idle', 'reuse', 'echild'):
            with self.subTest(mode=mode):
                result = subprocess.run([self.fixture, mode, self.digest], check=True,
                                        text=True, capture_output=True, timeout=10)
                self.assertEqual(result.stdout.strip(),
                                 'retired, unrelated status intact, four slots usable')
