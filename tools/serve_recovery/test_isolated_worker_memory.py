"""Run actual isolated worker processes with a deterministic host memory limit."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class IsolatedWorkerMemoryTest(unittest.TestCase):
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
