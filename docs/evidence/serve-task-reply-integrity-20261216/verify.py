"""Replay persisted task upgrades and recorded tool turns with no network IO."""
from hashlib import sha256
import gzip
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-reader-formats-20261216'
sys.path[:0] = [str(ROOT), str(PRIOR)]
from tools.project_tasks import engine, migration, migration_fixtures, store
from tools.project_tasks.test_transport_deadline import TransportFixture, reply
from continuity import CAPTURES, read, replay


def verify_source(label, commit, releases, pos):
    item = releases[pos]
    assert item['source_commit'] == commit
    assert item['release'] == f'pr{label}-main-' + commit[:9]
    archive = HERE / f'pr{label}-source.tar.gz'
    assert item['evidence'] == archive.relative_to(ROOT).as_posix()
    assert sha256(archive.read_bytes()).hexdigest() == item['archive_sha256']
    prefix = f'pr{label}/source/'
    with tarfile.open(archive) as source:
        assert len(source.getmembers()) == len(engine.RUNTIME_FILES) == 18
        files = {name: sha256(source.extractfile(prefix + name).read()).hexdigest()
                 for name in engine.RUNTIME_FILES}
        previous = json.load(source.extractfile(prefix + migration.REGISTRY))
    assert previous['releases'] == releases[:-2] and files == item['runtime_sources']
    current = engine.sources()
    changes = [migration.REGISTRY, 'tools/project_tasks/transport.py']
    if label == '730':
        changes.insert(0, 'tools/examples/chat_client.py')
    assert sorted(k for k in current if current[k] != files[k]) == changes
    spec = dict(runtime_sources=files, budget_profile=engine.budget.PROFILE)
    with tempfile.TemporaryDirectory(dir=ROOT / 'build') as tmp:
        with patch.object(migration, 'REGISTRY', str(Path(tmp) / 'previous.json')):
            Path(migration.REGISTRY).write_text(json.dumps(previous))
            try:
                migration.supported(spec, current)
            except store.ContractError as error:
                assert error.code == 'runtime_unsupported'
            else:
                raise AssertionError('unregistered source was accepted')
        assert migration.supported(spec, current) == item['release']
        old = Path(tmp) / 'old'
        migration_fixtures.extract_runtime(pos, old)
        helper = HERE.parent / 'serve-task-source-upgrade-20261214/verify.py'
        writer = json.loads(subprocess.check_output(
            [sys.executable, '-IB', helper, '--old-writer', old]))
        assert writer['runtime'] == files
        module = importlib.util.spec_from_file_location('history', helper)
        history = importlib.util.module_from_spec(module)
        module.loader.exec_module(history)
        result = history.verify_anchor(old, writer)
    assert result['verified_snapshot'] and result['altered_source'] == 'runtime_unsupported'
    assert result['repeated_tool_reads'] == 0 and result['explicit_known_result_model_calls'] == 1
    assert {task['before'] for task in result['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    for name, task in result['tasks'].items():
        assert task['before'] == task['after'] == writer['states'][name]['state']
        assert writer['states'][name]['automatic_retry'] is False
    return dict(commit=commit, affected=changes, source_digest=store.digest(files),
                reader_digest=store.digest(current), states=writer['states'], checked=result)


def verify_transport():
    # The bytes after the HTTP header come from the Thor captures. Reconstruct
    # both kinds of framing and inject transport faults without a TLS listener.
    tasks = json.loads(gzip.decompress((CAPTURES / 'wire.json.gz').read_bytes()))
    peer = TransportFixture()
    accepted = rejected = 0
    for task in tasks.values():
        for item in task['exchanges']:
            body = item['stream'].encode()
            expected = engine.chat.read_sse(io.BytesIO(body))
            assert item['request']['stream'] is True

            def send(**options):
                saved = []
                raw = reply(body, b'text/event-stream', **options)
                result = peer.run_request(raw, step=0, fragment=131,
                    invoke=lambda c: c.complete(item['request'], sink=saved.append))
                assert b''.join(saved) == body
                return result

            for framing in ('length', 'chunked'):
                assert send(framing=framing) == expected
                accepted += 1
            for options, failure in [
                    (dict(framing='short'), ConnectionError),
                    (dict(framing='unfinished'), ConnectionError),
                    (dict(framing='ambiguous'), store.ContractError),
                    (dict(extra=b'Content-Range: bytes 0-4/10\r\n'), store.ContractError),
                    (dict(extra=b'Content-Type: application/json\r\n'), store.ContractError)]:
                with peer.assertRaises(failure):
                    send(**options)
                rejected += 1
            assert peer.peer.closed and all(f.closed for f in peer.peer.files)
    assert (accepted, rejected) == (24, 60)
    return dict(accepted=accepted, rejected=rejected)


def review():
    (ROOT / 'build').mkdir(exist_ok=True)
    versions = read(ROOT / migration.REGISTRY)['releases']
    sources = read(HERE / 'sources.json')
    reports = {name: verify_source(name, sources[name], versions, i)
               for i, name in enumerate(('730', '731'), start=len(versions) - 2)}
    assert reports['730']['reader_digest'] == reports['731']['reader_digest']
    assert reports['730']['states'] == reports['731']['states']
    traces = replay()
    assert traces == read(PRIOR / 'task-replay.json')
    previous = read(PRIOR / 'upgrade.json')
    first = read(HERE.parent / 'serve-chat-argument-budgets-20261216/upgrade.json')
    assert previous['reader_digest'] == reports['730']['source_digest']
    assert previous['source_digest'] == first['reader_digest'] == store.digest(versions[-3]['runtime_sources'])
    assert first['source_digest'] == store.digest(versions[-4]['runtime_sources'])
    assert all(row['reader'] == first['source_digest'] for row in traces.values())
    return dict(upgrades=reports, traces=traces, http=verify_transport())


if __name__ == '__main__':
    report = review()
    assert report == read(HERE / 'observed.json')
    device = read(HERE / 'thor.json')
    assert device['approved_runtime'] == sha256((ROOT / migration.REGISTRY).read_bytes()).hexdigest()
    assert device['sources'] == read(HERE / 'sources.json')
    assert device['isolated_sqlite'] and not device['real_ledger_modified']
    assert device['recorded_tls_messages'] == 12 and device['model_starts'] == 0
    assert device['live_tool_requests'] == 0 and device['automatic_migration'] is False
    for suite, count in [('transport_deadline', 14), ('tasks', 26), ('migration', 18)]:
        log = (HERE / (suite + '.log')).read_text()
        assert f'Ran {count} tests in ' in log and log.rstrip().endswith('\nOK')
        assert log.count(' ... ok\n') == count
    before = (HERE / 'before.log').read_text()
    assert 'FAILED (failures=38)' in before and "('COMPLETED', 2, 1)" in before
    assert before.count('FAIL: test_typed_replies_require_unambiguous_complete_http') == 36
    print('Verified 58 task tests, eight SQLite states, six tool exchanges and 84 HTTP replays.')
