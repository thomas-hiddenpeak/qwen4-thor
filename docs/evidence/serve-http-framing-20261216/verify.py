"""Reproduce direct client framing checks and three explicit task upgrades."""
from hashlib import sha256
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-task-reply-integrity-20261216'
sys.path.insert(0, str(ROOT))
from tools.ci.client_handoff import FILES
from tools.project_tasks import engine, migration, migration_fixtures, store


def read(path):
    return json.loads(path.read_bytes())


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def direct(library):
    return json.loads(subprocess.check_output(
        [sys.executable, '-IB', HERE / 'replay.py', library], timeout=45))


def review():
    captured = module('task_http', PRIOR / 'verify.py')
    prior = read(PRIOR / 'observed.json')
    assert captured.replay() == prior['traces']
    assert captured.verify_transport() == prior['http']
    current = engine.sources()
    versions = read(ROOT / migration.REGISTRY)['releases']
    commits = {**read(PRIOR / 'sources.json'), **read(HERE / 'sources.json')}
    helper = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
    history = module('history', helper)
    (ROOT / 'build').mkdir(exist_ok=True)
    reports = {}
    for i, label in enumerate(('730', '731', '732'), start=len(versions)-3):
        source = versions[i]
        assert source['source_commit'] == commits[label]
        assert source['release'] == 'pr' + label + '-main-' + commits[label][:9]
        origin = HERE if label == '732' else PRIOR
        assert ROOT / source['evidence'] == origin / f'pr{label}-source.tar.gz'
        old = source['runtime_sources']
        assert old.keys() == current.keys() and len(old) == 18
        changed = sorted(k for k in current if current[k] != old[k])
        expected = ['tools/examples/deadline_http.py', migration.REGISTRY,
                    'tools/project_tasks/transport.py']
        if label == '730':
            expected.insert(0, 'tools/examples/chat_client.py')
        assert changed == expected
        digest = store.digest(old)
        if label == '732':
            assert digest == prior['upgrades']['731']['reader_digest']
        else:
            assert digest == prior['upgrades'][label]['source_digest']
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
            path = Path(temp) / 'old'
            migration_fixtures.extract_runtime(i, path)
            registry = path / migration.REGISTRY
            assert read(registry)['releases'] == versions[:(-1 if label == '732' else -3)]
            spec = dict(runtime_sources=old, budget_profile=engine.budget.PROFILE)
            with patch.object(migration, 'REGISTRY', str(registry)):
                try:
                    migration.supported(spec, current)
                except store.ContractError as error:
                    assert error.code == 'runtime_unsupported'
                else:
                    raise AssertionError('unregistered source was accepted')
            assert migration.supported(spec, current) == source['release']
            writer = json.loads(subprocess.check_output(
                [sys.executable, '-IB', helper, '--old-writer', path]))
            assert writer['runtime'] == old and writer['states'] == prior['upgrades']['731']['states']
            verified = history.verify_anchor(path, writer)
            assert verified == prior['upgrades']['731']['checked']
            assert verified['repeated_tool_reads'] == 0 and verified['verified_snapshot']
            reports[label] = dict(source_digest=digest, affected=changed, states=verified)
            if label == '732':
                before = direct(path)
    after = direct(ROOT)
    assert before.keys() == after.keys() == {'json', 'sse', 'cancel', 'history'}
    for name, items in before.items():
        assert after[name].keys() == items.keys() and len(items) == 13
        for case, (wire, result) in items.items():
            assert result == 'accepted' and wire == after[name][case][0]
            expected = ('accepted' if case in ('fixed', 'eof', 'chunks') else
                        'IncompleteRead' if case == 'last-line' else 'InvalidFraming')
            assert after[name][case][1] == expected
    return dict(upgrades=reports, reader_digest=store.digest(current),
                before=before, after=after, task_http=prior['http'])


def verify():
    older = read(HERE.parent / 'serve-chat-reply-integrity-20261216/readback.json')
    meta = read(HERE / 'readback.json')
    assert meta['previous_archive_sha256'] == older['final_archive_sha256'] != meta['final_archive_sha256']
    assert len(FILES) == 8 and meta['files'] == {
        f: sha256((ROOT / f).read_bytes()).hexdigest() for f in FILES}
    assert meta['changed'] == [f for f in FILES if older['files'][f] != meta['files'][f]] == [
        'tools/examples/deadline_http.py']
    actual = review()
    assert actual == read(HERE / 'observed.json')
    device = read(HERE / 'thor.json')
    assert device['reader_digest'] == actual['reader_digest']
    assert device['isolated_sqlite'] and not device['real_ledger_modified']
    assert device['model_starts'] == device['live_tool_requests'] == 0
    assert device['recorded_tls_messages'] == 12
    logs = json.loads(gzip.decompress((HERE / 'tests.json.gz').read_bytes()))
    assert 'FAILED (failures=17)' in logs['before']
    names = set()
    for key, count in [('chat_client', 119), ('transport_deadline', 14),
                       ('tasks', 26), ('migration', 18)]:
        log = logs[key]
        assert log.rstrip().endswith('\nOK') and f'Ran {count} tests in' in log
        passed = {s for s in log.splitlines() if s.endswith(' ... ok')}
        assert len(passed) == count and not names.intersection(passed)
        names.update(passed)
    assert len(names) == 177
    print('Verified 177 tests, 52 direct comparisons, 84 task replays and 12 SQLite upgrades.')


if __name__ == '__main__':
    verify()
