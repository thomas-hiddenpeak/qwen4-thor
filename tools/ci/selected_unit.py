"""Run one selected suite and reject an empty or entirely skipped selection."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

if __name__ == '__main__':
    path = Path(sys.argv[1])
    if path.suffix == '.py':
        sys.path.insert(0, str(Path.cwd()))
        suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.testsRun <= len(result.skipped):
            raise SystemExit(1)
    elif path.suffix == '.mjs':
        run = subprocess.run(['node', '--test', '--test-reporter=tap', path], capture_output=True, text=True)
        sys.stdout.write(run.stdout)
        sys.stderr.write(run.stderr)
        if run.returncode or not re.search(r'^# pass [1-9][0-9]*$', run.stdout, re.M):
            raise SystemExit(run.returncode or 1)
    else:
        raise SystemExit('Expected a Python or Node test')
