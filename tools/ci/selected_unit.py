"""Run one selected suite and reject an empty or entirely skipped selection."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

CHAT_JS_TEST = 'tools/examples/js/test_chat_client.mjs'


@contextmanager
def pinned_node_sdk(existing=None):
    configured = os.environ.get('Q4T_NODE_SDK_DIR')
    if configured or (existing and existing.is_dir()):
        yield Path(configured) if configured else existing
        return
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix='contract-sdk-') as sdk:
        for name in ('package.json', 'package-lock.json'):
            shutil.copyfile(Path('tools/serve_protocol') / name, Path(sdk) / name)
        subprocess.run(['npm', 'ci', '--prefix', sdk, '--ignore-scripts', '--no-audit', '--no-fund'], check=True)
        yield Path(sdk)


@contextmanager
def node_environment(path):
    if path.as_posix() != CHAT_JS_TEST or os.environ.get('Q4T_NODE_SDK_DIR'):
        yield None
        return
    with pinned_node_sdk() as sdk:
        yield dict(os.environ, Q4T_NODE_SDK_DIR=str(sdk))


if __name__ == '__main__':
    path = Path(sys.argv[1])
    if path.suffix == '.py':
        sys.path.insert(0, str(Path.cwd()))
        suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.testsRun <= len(result.skipped):
            raise SystemExit(1)
    elif path.suffix == '.mjs':
        with node_environment(path) as env:
            run = subprocess.run(['node', '--test', '--test-reporter=tap', path],
                                 capture_output=True, text=True, env=env)
        sys.stdout.write(run.stdout)
        sys.stderr.write(run.stderr)
        if run.returncode or not re.search(r'^# pass [1-9][0-9]*$', run.stdout, re.M):
            raise SystemExit(run.returncode or 1)
    else:
        raise SystemExit('Expected a Python or Node test')
