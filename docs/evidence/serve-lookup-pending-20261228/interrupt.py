"""Terminate only a disposable host child at each polling journal boundary."""
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import platform
import runpy
import sys
import tempfile
from unittest.mock import patch

helpers = runpy.run_path(str(Path(__file__).with_name('matrix.py')))
lookup, inputs, watch, record = (helpers[k] for k in ('lookup', 'inputs', 'watch', 'RECORD'))


@contextmanager
def expect(error):
    try:
        yield
    except error:
        pass
    else:
        raise AssertionError(error.__name__)


def crash(root, turn, method):
    api = inputs(turn == 'answer', True)
    if api.options['beta']:
        def routed(method):
            def send(*args, **opts):
                assert opts.pop('extra_query') == {'beta':'true'}
                return method(*args, **opts)
            return send
        api.create, api.retrieve = routed(api.create), routed(api.retrieve)
    app = lookup.ResponsesReleaseLookup(root, api, **api.options)
    with watch(record) as events:
        if turn == 'answer':
            api.cut = 2
            with expect(lookup.responses.ResponseStreamProtocolError):
                app.start(capabilities=api.caps)
        pid = os.fork()
        if not pid:
            # A real process exit discards the live generator and its lock.
            try:
                api.pending = 'in_progress'
                with patch.object(lookup._PollHistory, method, lambda *args: os._exit(77)):
                    action = app.start if turn == 'call' else app.resume
                    action(capabilities=api.caps)
            finally:
                os._exit(78)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        staged = root / (turn + '-poll-tip.next')
        assert code == 77 and staged.is_file()
        intent = lookup._load(root / 'intent')
        if turn == 'call':
            assert not (root/'call-id').exists()
            api.call['metadata'] = intent['call']['body']['metadata']
        files = {p.name:p.read_bytes() for p in root.iterdir()}
        with expect(lookup.ReleaseLookupError):
            app.resume()
        assert files == {p.name:p.read_bytes() for p in root.iterdir()}
        assert events() == ([] if turn == 'call' else [32,16])
        rejected = []

        def conflict(name):
            before = {p.name:p.read_bytes() for p in root.iterdir()}
            count = len(api.requests)
            with expect(lookup.UnresolvedRead):
                app.resume(capabilities=api.caps)
            assert before == {p.name:p.read_bytes() for p in root.iterdir()}
            assert len(api.requests) == count and events() == []
            rejected.append(name)

        # These are actual reservations left by the exited child. No prior
        # tip is valid for its first observation, even if the bytes match.
        tip = root / (turn + '-poll-tip')
        lookup.store.write_new(tip, staged.read_bytes())
        conflict('unexpected_tip')
        tip.unlink()
        if turn == 'answer':
            history = root / 'answer-history'
            history.unlink()
            conflict('missing_history')
            lookup.store.write_new(history, files[history.name])
            log = lookup._AnswerEvents(root, lookup._load(root / 'result')['answer'], intent['version'])
            rows = list(log.read())
            assert len(rows) == 2
            log.path.unlink()
            log.create()
            for row in rows:
                row['response']['created_at'] += 1
                log.record(lookup.store.encode(row))
            conflict('different_stream_time')
            log.path.write_bytes(files[log.path.name])
        assert files == {p.name:p.read_bytes() for p in root.iterdir()}
        original = getattr(api, turn)
        original['created_at'] += 1
        with expect(lookup.responses.ResponseStreamProtocolError):
            app.resume(capabilities=api.caps)
        assert not staged.exists() and events() == []
        assert not (root/'final').exists()
        original['created_at'] -= 1
        proof = app.resume(capabilities=api.caps)
        assert proof == app.resume() and proof['publication_revision'] == 798
        assert events() == ([32,16] if turn == 'call' else [])
    return dict(turn=turn, boundary=method, exit=code, protected_read=True, offline_unchanged=True,
                conflicts_stopped_without_changes_or_sends=rejected,
                poll_recovered=True, observed_requests=[r[0] for r in api.requests], revision=798)


def compare(root, old, new):
    api = inputs(False, False)
    first, second = (module.ResponsesReleaseLookup(root, api, **api.options) for module in (old, new))
    with watch(record) as events:
        api.pending = 'in_progress'
        with expect(lookup.responses.ResponsePending):
            first.start(capabilities=api.caps)
        api.pending = None
        version = lookup._load(root/'intent')['version']
        assert events() == []
        before = {p.name:p.read_bytes() for p in root.iterdir()}
        if old is lookup:
            with expect(ValueError):
                second.resume(capabilities=api.caps)
            assert before == {p.name:p.read_bytes() for p in root.iterdir()}
            assert len(api.requests) == 1
            second = first
        proof = second.resume(capabilities=api.caps)
        assert proof == first.resume() and proof['publication_revision'] == 798
        assert events() == [32,16]
    return dict(writer=version, original_files_preserved=all(
        (root/k).read_bytes() == v for k, v in before.items()),
        observed_requests=[r[0] for r in api.requests], revision=798,
        older_reader_stopped=old is lookup)


if __name__ == '__main__':
    assert __debug__
    spec = importlib.util.spec_from_file_location('previous_lookup', sys.argv[1])
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    result = dict(arch=platform.machine(),
                  model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode())
    with tempfile.TemporaryDirectory(dir='build') as temp:
        base = Path(temp).resolve()
        result['cuts'] = [crash(base/(turn + method), turn, method)
                          for turn in ('call', 'answer') for method in ('_append', '_publish')]
        result['versions'] = [compare(base/'old', old, lookup), compare(base/'new', lookup, old)]
    print(json.dumps(result, indent=2))
