"""Run one selected suite and reject an empty or entirely skipped selection."""
import ast
from contextlib import contextmanager
from importlib import metadata, util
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
COMPLETIONS_JS_TEST = 'tools/serve_completions/test_sdk.mjs'
# These standalone scripts assert at module scope and print a JSON result.
EVAL_JS_TESTS = {
    'tools/serve_responses/test_eval_pages.mjs': 'verified_pages',
    'tools/serve_responses/test_eval_required_fields.mjs': 'required_fields',
}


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
    if (path.as_posix() not in (CHAT_JS_TEST, COMPLETIONS_JS_TEST, *EVAL_JS_TESTS)
            or os.environ.get('Q4T_NODE_SDK_DIR')):
        yield None
        return
    with pinned_node_sdk() as sdk:
        yield dict(os.environ, Q4T_NODE_SDK_DIR=str(sdk))


RESPONSE_READER_TESTS = {'tools/serve_responses/test_compact_client.py',
                         'tools/serve_responses/test_eval_client.py',
                         'tools/serve_responses/test_program_client.py'}
READER_SDK = '2.8.1'
SCHEMA_REQUIREMENTS = Path('tools/serve_protocol/requirements-schema.txt')
SCHEMA_DRIVERS = {'tools/serve_chat_input/test_acceptance.py',
                  'tools/serve_sampling/test_acceptance.py'}
SCHEMA_SUITES = SCHEMA_DRIVERS | {'tools/serve_chat_storage/test_contract.py',
                                   'tools/serve_responses/test_contract.py',
                                   'tools/serve_responses/test_web_contract.py'}
POLICY_SUITES = {'tools/serve_recovery/test_' + name + '.py' for name in (
    'quota_admin', 'quota_usage_admin', 'quota_runtime', 'quota_managed',
    'usage_management', 'usage_runtime', 'usage_store')}


@contextmanager
def policy_fixture(path):
    if path.as_posix() not in POLICY_SUITES or os.environ.get('Q4T_LIMITS_FIXTURE'):
        yield
        return
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix='contract-policy-') as tmp:
        target = 'q4t_client_policy_fixture'
        subprocess.run(['cmake', '-S', 'tests/host', '-B', tmp,
                        '-DCMAKE_CXX_COMPILER=g++-14',
                        '-DQ4T_CLIENT_POLICY_FIXTURE_ONLY=ON'], check=True)
        subprocess.run(['cmake', '--build', tmp, '--target', target, '--parallel', '2'],
                       check=True)
        os.environ['Q4T_LIMITS_FIXTURE'] = str(Path(tmp)/target)
        try:
            yield
        finally:
            os.environ.pop('Q4T_LIMITS_FIXTURE')


def schema_suite(path):
    # These suites import the Responses contract and its pinned validator.
    if path.as_posix() in ('tools/serve_responses/test_batches_acceptance.py',
                           'tools/serve_responses/test_agent_history_contract.py'):
        return True
    if path.suffix != '.py':
        return False
    if path.parent != SCHEMA_REQUIREMENTS.parent and path.as_posix() not in SCHEMA_SUITES:
        return False
    for node in ast.walk(ast.parse(path.read_bytes())):
        if isinstance(node, ast.ImportFrom):
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [item.name for item in node.names]
        else:
            continue
        if any(name in ('jsonschema', 'referencing', 'tools.serve_protocol.check_contract')
               for name in names):
            return True
    return False


def schema_versions_match():
    for line in SCHEMA_REQUIREMENTS.read_text().splitlines():
        if not line or line.startswith('#'):
            continue
        name, expected = line.split('==')
        try:
            if metadata.version(name) != expected:
                return False
        except metadata.PackageNotFoundError:
            return False
    return True


def install_test_env(directory, *requirements):
    """Install wheels into a private interpreter, including on minimal Thor images."""
    python = Path(directory) / 'bin/python'
    if util.find_spec('ensurepip') is None:
        subprocess.run([sys.executable, '-IB', '-m', 'venv', '--without-pip', directory], check=True)
        installer = [sys.executable, '-IB', '-m', 'pip', '--python', python]
    else:
        subprocess.run([sys.executable, '-IB', '-m', 'venv', directory], check=True)
        installer = [python, '-IB', '-m', 'pip']
    subprocess.run([*installer, 'install', '--disable-pip-version-check',
                    '--only-binary=:all:', *requirements], check=True)
    return python


@contextmanager
def schema_python():
    if configured := os.environ.get('Q4T_SCHEMA_PYTHON'):
        yield Path(configured)
        return
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix='schema-contract-') as tmp:
        yield install_test_env(tmp, '--retries', '1', '--timeout', '20', '-r', SCHEMA_REQUIREMENTS)


@contextmanager
def python_reader_sdk():
    if plan := os.environ.get('Q4T_SDK_PLAN'):
        yield Path(json.loads(Path(plan).read_bytes())['sdks']['python-' + READER_SDK])
        return
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build, prefix='reader-sdk-') as tmp:
        yield install_test_env(tmp, 'openai==' + READER_SDK, 'pydantic==2.14.3')


def run_node(path):
    # `node --test` counts loading an empty file as one passing test. Run
    # this one module directly and keep the reporter separate from stdout.
    build = Path.cwd() / 'build'
    build.mkdir(exist_ok=True)
    with node_environment(path) as env, tempfile.TemporaryDirectory(dir=build, prefix='tap-') as tmp:
        report = Path(tmp) / 'results.tap'
        # Realtime journal tests require an absolute, private artifact root.
        env = dict(os.environ if env is None else env)
        env.setdefault('Q4T_TEST_OUTPUT_DIR', tmp)
        run = subprocess.run(['node', '--test-reporter=tap', '--test-reporter-destination=' + str(report),
                              path], capture_output=True, text=True, env=env)
        sys.stdout.write(run.stdout)
        sys.stderr.write(run.stderr)
        tap = report.read_text() if report.is_file() else ''
        sys.stdout.write(tap)
        if run.returncode:
            raise SystemExit(run.returncode)
        if counter := EVAL_JS_TESTS.get(path.as_posix()):
            result = json.loads(run.stdout)
            count = result.get(counter) if isinstance(result, dict) else None
            if type(count) is not int or count <= 0:
                raise SystemExit(f'Expected a positive {counter} count from {path}')
        elif not (re.search(r'^# pass [1-9][0-9]*$', tap, re.M)
                  and re.search(r'^# fail 0$', tap, re.M)):
            raise SystemExit(f'No passing Node test result for {path}')


if __name__ == '__main__':
    path = Path(sys.argv[1])
    if (path.as_posix() == 'tools/native_embedding/test_acceptance.py'
            and util.find_spec('numpy') is None):
        if sys.argv[2:] == ['--embedding-env']:
            sys.exit('Embedding comparison needs NumPy in its private test environment')
        build = Path.cwd() / 'build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=build, prefix='embedding-contract-') as tmp:
            python = install_test_env(tmp, '--retries', '1', '--timeout', '20', 'numpy==1.26.4')
            subprocess.run([python, '-IB', Path(__file__).resolve(), path, '--embedding-env'],
                           check=True)
        sys.exit(0)
    if schema_suite(path) and not schema_versions_match():
        if sys.argv[2:] == ['--schema-env']:
            sys.exit('Schema validation environment does not match the pinned versions')
        with schema_python() as python:
            subprocess.run([python, '-IB', Path(__file__).resolve(), path, '--schema-env'],
                           check=True)
        sys.exit(0)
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
        with policy_fixture(path):
            suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.testsRun <= len(result.skipped):
            raise SystemExit(1)
    elif path.suffix == '.mjs':
        run_node(path)
    else:
        raise SystemExit('Expected a Python or Node test')
