"""Verify native wire captures, source identities and the four-state upgrade."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent/'serve-tool-stream-20261108/business-01'
JS = 'tools/examples/js/chat_client.mjs'
PYTHON = 'tools/examples/chat_client.py'
sys.path.insert(0, str(ROOT))
from tools.project_tasks import engine, migration, store


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_node(rows, historical):
    outcomes = {}
    for mode, paths in (('auto-json', ['docs/MODEL.md']),
                        ('parallel', ['docs/MODEL.md', 'docs/ARCHITECTURE.md']),
                        ('models', ['qwen3.8-flash-next'])):
        keys = ['original', 'charset', 'created', 'accepted', 'partial', 'wrong-type', 'missing-type']
        if mode != 'models':
            keys += ['error-null', 'error-0', 'error-false', 'error-""']
        for key in keys:
            accepted = (mode == 'parallel' or key != 'missing-type') if historical else key in ('original', 'charset')
            outcomes[mode+'/'+key] = paths if accepted else dict(
                error='ProtocolError', captured=not historical or mode != 'models')
    assert len(outcomes) == 29 and rows == outcomes


def check_python(rows, historical):
    valid = {'original', 'model', 'request_id', 'n'} if historical else {'original', 'reset', 'insert'}
    outcomes = {}
    for name, paths in (('auto-json', ['docs/MODEL.md']),
                        ('parallel', ['docs/MODEL.md', 'docs/ARCHITECTURE.md'])):
        for key in ('original', 'model', 'request_id', 'n', 'reset', 'insert'):
            outcomes[name+'/'+key] = paths if key in valid else 'ProtocolError'
    assert rows == outcomes


result = read(HERE/'thor.json')
assert result['arch'] == 'aarch64' and 'Thor' in result['model']
packaged = read(HERE.parent/'serve-inference-contract-release-20261214/registration/packaged-readers.json')
old_reader = read(HERE.parent/'serve-chat-stream-identity-20261214/change-validation.json')['inputs']
assert set(result['rev782']) == {'primary', 'fallback'}
for name in (PYTHON, JS):
    assert all(row[name] == packaged['clients'][name] for row in result['rev782'].values())
    assert result['candidate'][name] == digest(ROOT/name)
    assert len({result['candidate'][name], old_reader[name], packaged['clients'][name]}) == 3
assert set(result['before']) == {'node-primary-7.47.0', 'node-fallback-6.34.0', 'node-source-7.47.0',
                                 'python-primary', 'python-fallback', 'python-main'}
for label, group in result['before'].items():
    (check_python if label.startswith('python') else check_node)(group, True)
for version in ('7.47.0', '6.34.0'):
    check_node(result['after'][version], False)
check_python(result['after']['python'], False)
if len(sys.argv) == 3:
    sdk, version = sys.argv[1:]
    replay = subprocess.check_output(['node', HERE/'replay.mjs', ROOT/JS, sdk, version, BASE],
                                     cwd=ROOT, timeout=30)
    assert json.loads(replay) == result['after'][version]
elif len(sys.argv) != 1:
    raise SystemExit('Expected optional SDK directory and version')
upgrade = read(HERE/'upgrade.json')
assert upgrade['commit'] == result['prior']
prior, = [entry for entry in read(ROOT/migration.REGISTRY)['releases']
          if entry.get('source_commit') == result['prior']]
assert prior['evidence'] == str((HERE/'source-history.tar.gz').relative_to(ROOT))
assert prior['archive_sha256'] == upgrade['archive_sha256'] == digest(HERE/'source-history.tar.gz')
assert prior['runtime_sources'][PYTHON] == old_reader[PYTHON]
assert upgrade['source_digest'] == store.digest(prior['runtime_sources'])
assert upgrade['reader_digest'] == store.digest(engine.sources())
assert sorted(k for k,v in engine.sources().items() if prior['runtime_sources'][k] != v) == [
    PYTHON, migration.REGISTRY]
check = upgrade['checked']
assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
assert {v['before'] for v in check['tasks'].values()} == {
    'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
assert all(v['before'] == v['after'] for v in check['tasks'].values())
print('PASS 29 Node cases per SDK, 12 Python capture cases and four historical task states')
