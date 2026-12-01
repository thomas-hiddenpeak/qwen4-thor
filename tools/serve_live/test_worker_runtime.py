"""A real ELF with a removable dependency exercises the optional worker preflight."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

from .worker_runtime import check


class WorkerRuntimeTest(unittest.TestCase):
    def test_removed_library_and_changed_worker_are_distinguishable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lib = root/'libq4t_probe_fixture.so'
            binary = root/'q4t-live-sip'
            subprocess.run(['cc','-shared','-fPIC','-Wl,-soname,'+lib.name,'-x','c','-','-o',lib],
                           text=True,input='int probe(void) {return 42;}',check=True)
            subprocess.run(['cc','-x','c','-','-x','none',str(lib),'-Wl,-rpath,'+str(root),
                            '-o',binary],text=True,input='extern int probe(void); int main(void){return probe();}',check=True)
            pin = hashlib.sha256(binary.read_bytes()).hexdigest()
            check(binary,pin)
            lib.unlink()
            with self.assertRaisesRegex(RuntimeError,r'libq4t_probe_fixture\.so'):
                check(binary,pin)
            with self.assertRaisesRegex(RuntimeError,'identity differs'):
                check(binary,'0'*64)
