"""Exercise the previous reader and the new reader in separate processes."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedChat, RecordedResponses, lookup

BASE = 'e097d8ddbf4d949a4e7703dbd3ac6aef6156e6fc856b2ef851ced08f42868bc1'


def reader(path):
    assert sha256(Path(path).read_bytes()).hexdigest() == BASE
    spec = importlib.util.spec_from_file_location('legacy', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(path, root, endpoint, structured, action):
    app = reader(path) if action.startswith('old') else lookup
    chat = endpoint == 'chat'
    rec = RecordedChat() if chat else RecordedResponses()
    if structured:
        rec.structured()
    if chat:
        first = rec.wire['tool-first'].split('\r\n\r\n')
        rec.wire['tool-first'] = '\r\n\r\n'.join(first[:2] + ['data: {'])
        job = app.ChatReleaseLookup(root, rec.api, structured=structured, **rec.options)
        calls = rec.calls
    else:
        rec.cut = 5
        job = app.ResponsesReleaseLookup(root, rec, structured=structured, **rec.options)
        calls = rec.requests
        if not action.endswith('start'):
            rec.answer['metadata'] = lookup._load(root/'result')['answer']['body']['metadata']

    def snapshot():
        return {p.name: p.read_bytes() for p in root.iterdir()}

    with patch.object(app, '_read_revision', wraps=app._read_revision) as read:
        if action.endswith('start'):
            expected = app.chat_client.ProtocolError if chat else app.responses.ResponseStreamProtocolError
            try:
                job.start(capabilities=rec.caps)
                raise AssertionError('missing interruption')
            except expected:
                outcome = 'cut'
        elif action.endswith('reject'):
            before = snapshot()
            try:
                job.resume(capabilities=rec.caps)
                raise AssertionError('legacy reader accepted v4')
            except ValueError:
                assert before == snapshot() and not calls and not read.called
                outcome = 'rejected'
        else:
            proof = job.resume(capabilities=rec.caps)
            assert proof['publication_revision'] == 792
            outcome = lookup.store.digest(proof)
    return dict(action=action, calls=[row[0] for row in calls], reads=read.call_count, outcome=outcome)


def series(path, endpoint, structured, old):
    with tempfile.TemporaryDirectory(dir='.q4t-work') as parent:
        root = Path(parent).resolve()/'operation'
        actions = (['old-start', 'resume', 'old-offline'] if old else
                   ['start', 'old-reject', 'resume', 'old-reject', 'offline'])
        rows = [json.loads(subprocess.check_output([sys.executable, '-IB', __file__, path,
                           str(root), endpoint, str(int(structured)), a])) for a in actions]
        version = lookup._load(root/'intent')['version']
        assert version == endpoint + ('-release-v3' if old else '-release-v4')
        assert rows[-1]['outcome'] == rows[actions.index('resume')]['outcome']
        assert sum(row['reads'] for row in rows) == 1
        assert [c for row in rows for c in row['calls']] == (
            ['tool-first', 'tool-lookup', 'answer-first'] if endpoint == 'chat' else
            ['call-create', 'answer-create', 'answer-get'])
        return dict(version=version, structured=structured, steps=rows)


if __name__ == '__main__':
    if len(sys.argv) == 2:
        runs = [series(sys.argv[1], ep, structured, old) for ep in ('chat', 'responses')
                for structured in (False, True) for old in (True, False)]
        print(json.dumps(dict(previous_sha256=BASE, runs=runs), indent=2))
    else:
        _, file, root, endpoint, structured, action = sys.argv
        print(json.dumps(step(file, Path(root), endpoint, bool(int(structured)), action)))
