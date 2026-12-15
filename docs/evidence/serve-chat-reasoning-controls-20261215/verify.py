"""Offline checks for recorded Chat controls, package deltas and journal recovery."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-schema-values-20261215'
ISSUED = HERE.parent / 'serve-runtime-safety-release-20261215'
sys.path.insert(0, str(HERE))
from replay import cases


def read(path):
    return json.loads(path.read_bytes())


def replay(script, *args):
    return json.loads(subprocess.check_output(
        [sys.executable, '-IB', HERE / script, ROOT / 'tools/examples', *args], cwd=ROOT, timeout=30))


def clients():
    expected = {r['label']: [r['expected'], 1] for r in cases()}
    assert len(expected) == 39 and list(expected.values()).count(['invalid', 1]) == 30
    assert replay('replay.py') == read(HERE / 'candidate.json') == expected
    before = {k: ['ok', 1] for k in expected}
    for tag in ('primary', 'fallback', 'original'):
        assert read(HERE / (tag + '.json')) == before
    for version in ('6.34.0', '7.47.0'):
        result = read(HERE / ('node-' + version + '.json'))
        assert result['version'] == version
        assert result['results'] == dict(original=before, primary=before, fallback=before, candidate=expected)

    auto = {k: ['RECORDS_INVALID', 0] for k in expected if k.startswith('project-read_')}
    assert len(auto) == 6
    assert read(HERE / 'original-auto.json') == read(HERE / 'candidate-auto.json') == auto
    assert replay('replay.py', '--journal', '--keep-auto') == auto
    pending = ['TOOLS_PENDING', 1]
    assert read(HERE / 'original-journal.json') == {k: pending for k in auto}
    assert replay('replay.py', '--journal') == read(HERE / 'candidate-journal.json') == dict(
        auto, **{'project-read_original': pending})


def packages():
    host = read(HERE / 'thor.json')
    assert host['model_starts'] == host['tool_dispatches'] == host['model_requests'] == 0
    assert host['registered_revision'] == read(ISSUED / 'issued.json')['publication']['publication_revision'] == 784
    pins = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    change = read(HERE / 'semantics.json')
    assert set(change) == {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    current = read(HERE / 'plan.json')
    previous = read(PRIOR / 'plan.json')
    previous['source_commit'] = current['source_commit']
    for role in ('primary', 'fallback'):
        issue = read(ISSUED / 'registration/packages.json')[role]
        seen = host['registered_clients'][role]
        assert seen['package'] == issue['manifest_sha256']
        assert len(seen['clients']) == 13 and seen['clients'] == issue['client_files']
        plan = previous['roles'][role]
        assert len(plan['files']) == 203 and len(plan['changes']) == 4
        for path, (old, new) in change.items():
            name = 'engine/clients/' + path
            assert plan['changes'][name] == seen['clients'][path]
            assert plan['files'][name] == old
            assert pins[path] == new == sha256((ROOT / path).read_bytes()).hexdigest()
            plan['files'][name] = new
    assert previous == current


def migration():
    log = read(HERE / 'upgrade.json')
    base = (HERE / 'base.txt').read_text().strip()
    registry = read(ROOT / 'tools/project_tasks/compatible_runtimes.json')
    entry, = [v for v in registry['releases'] if v.get('source_commit') == base]
    archive = HERE / 'source-history.tar.gz'
    assert log['commit'] == base and entry['archive_sha256'] == sha256(archive.read_bytes()).hexdigest()
    assert entry['evidence'] == archive.relative_to(ROOT).as_posix()
    with tarfile.open(archive) as tar:
        files = {item.name.removeprefix('pr635/source/'): sha256(tar.extractfile(item).read()).hexdigest()
                 for item in tar if item.isfile()}
    assert len(files) == 18 and files == entry['runtime_sources']
    assert log == replay('upgrade.py')
    checked = log['checked']
    assert checked['verified_snapshot'] and checked['altered_source'] == 'runtime_unsupported'
    assert not checked['repeated_tool_reads'] and checked['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in checked['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    for key, pair in checked['tasks'].items():
        assert pair['before'] == pair['after'] == log['states'][key]['state']
        assert not log['states'][key]['automatic_retry']


if __name__ == '__main__':
    clients()
    packages()
    migration()
    inventory = read(HERE / 'inventory.json')
    assert inventory['inventory_current'] and not inventory['errors'] and inventory['mutation_checks'] == 41
    for suite, count in dict(python=97, history=41, project=26, receipts=23, bridge=16, node6=107, node7=107).items():
        text = gzip.decompress((HERE / (suite + '.log.gz')).read_bytes()).decode()
        if suite.startswith('node'):
            first = gzip.decompress((HERE / ('first-' + suite + '.log.gz')).read_bytes()).decode()
            assert '# pass 105' in first and '# fail 2' in first
            assert all('Chat '+kind in first for kind in ('thinking budget differs', 'prediction usage differs'))
            assert f'# pass {count}' in text and '# fail 0' in text and '# skipped 0' in text
        else:
            assert f'Ran {count} tests' in text and text.strip().endswith('OK')
    tasks = (HERE / 'tasks.log').read_text()
    assert 'Ran 4 tests' in tasks and tasks.strip().endswith('OK')
    print('Verified 39 Chat cases per reader, 12 journal cases, four migration states and the installed pair.')
