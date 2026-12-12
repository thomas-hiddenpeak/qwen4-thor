"""Run one selected suite and reject an empty or entirely skipped selection."""
from contextlib import contextmanager
from importlib import metadata
import json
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


RESPONSE_READER_TESTS = {'tools/serve_responses/test_compact_client.py',
                         'tools/serve_responses/test_program_client.py'}
READER_SDK = '2.8.1'


@contextmanager
def python_reader_sdk():
    if plan := os.environ.get('Q4T_SDK_PLAN'):
        yield Path(json.loads(Path(plan).read_bytes())['sdks']['python-' + READER_SDK])
        return
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix='reader-sdk-') as tmp:
        subprocess.run([sys.executable, '-m', 'venv', tmp], check=True)
        python = Path(tmp) / 'bin/python'
        subprocess.run([python, '-m', 'pip', 'install', '--disable-pip-version-check',
                        '--only-binary=:all:', 'openai==' + READER_SDK, 'pydantic==2.14.3'],
                       check=True)
        yield python


if __name__ == '__main__':
    path = Path(sys.argv[1])
    if path.as_posix() in RESPONSE_READER_TESTS:
        if sys.argv[2:] != ['--reader-sdk']:
            with python_reader_sdk() as python:
                subprocess.run([python, '-IB', Path(__file__).resolve(), path, '--reader-sdk'],
                               check=True)
            sys.exit(0)
        if metadata.version('openai') != READER_SDK:
            sys.exit('Expected OpenAI Python SDK ' + READER_SDK)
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
