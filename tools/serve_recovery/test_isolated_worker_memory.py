"""Run actual isolated worker processes with a deterministic host memory limit."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class IsolatedWorkerMemoryTest(unittest.TestCase):
    def test_worker_limits_never_relax_stricter_inherited_settings(self):
        build = ROOT / 'build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as directory:
            exe = Path(directory) / 'inherited-limits'
            compiler = os.environ.get('CXX') or shutil.which('g++-14') or 'c++'
            subprocess.run([
                compiler, '-std=c++23', '-pthread', '-O1', '-Wall', '-Wextra', '-Werror',
                '-Iinclude', '-Isrc/server', 'tests/isolated_worker_limits_fixture.cpp',
                'src/server/grammar_process.cpp', 'src/server/worker_io_broker.cpp',
                '-o', exe,
            ], cwd=ROOT, timeout=120, check=True)
            run = subprocess.run([exe], cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                 check=True, timeout=15)
            common = ' 4194304/8388608 20/32 0/0 5/15 1048576/4194304'
            self.assertEqual(run.stdout.splitlines(), [
                'soft ready 67108864/134217728' + common,
                'hard ready 50331648/100663296' + common,
                'ceiling ready 134217728/134217728' + common,
                'oversized refused 67108864/134217728' + common,
            ])

    def test_shared_slots_refuse_before_spawn_and_recover(self):
        build = ROOT / 'build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build) as directory:
            exe = Path(directory) / 'isolated-memory'
            compiler = os.environ.get('CXX') or shutil.which('g++-14') or 'c++'
            subprocess.run([
                compiler, '-std=c++23', '-pthread', '-O1', '-Wall', '-Wextra', '-Werror',
                '-Iinclude', '-Isrc/server', '-DQ4T_GRAMMAR_PROCESS_TESTS=1',
                'tests/isolated_worker_memory_fixture.cpp', 'src/server/grammar_process.cpp',
                'src/server/worker_io_broker.cpp', '-Wl,--wrap=posix_spawn', '-o', exe,
            ], cwd=ROOT, timeout=120, check=True)
            run = subprocess.run([exe], cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                 check=True, timeout=25)
            self.assertEqual(run.stdout.splitlines(), [
                '12 domains refused before exec and recovered at exact headroom',
                'spawn rollback and deferred reap preserved ownership',
                'shared margin, one winner across domains, no children',
            ])
