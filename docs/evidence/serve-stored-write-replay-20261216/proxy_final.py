"""Recheck only the changed nginx routes after sharing both write headers."""
import hashlib
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
base=Path(__file__).resolve().parent
root,native,nginx,folder=map(Path,sys.argv[1:])
assert not folder.exists()
folder.mkdir(mode=0o700)
for filename in ('proxy.py','key_proxy.py'):
    # Run the same fixture and request set that exercised the native entrypoint.
    target=base/filename
    sys.argv=[str(target),str(root),str(native),str(nginx),str(folder/target.stem)]
    scope=ModuleType(target.stem)
    exec(compile(target.read_text().split('suite = unittest.TestSuite')[0],str(target),'exec'),scope.__dict__)
    case=scope.RoundTrip('test_retry_field')
    result=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([case]))
    if not result.wasSuccessful() or result.testsRun!=1 or result.skipped:
        sys.exit(1)
