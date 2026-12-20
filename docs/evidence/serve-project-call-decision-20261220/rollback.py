"""Run an older release lookup in its own process against the new receipts."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup, without_tool

BASE = '5c6f9c49b9de9a0655780d3abdd9c9386bd1faff25b786cb2b9c129e869f50ba'


def old_reader(file):
    assert sha256(Path(file).read_bytes()).hexdigest() == BASE
    spec = importlib.util.spec_from_file_location('legacy', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(file, root, manual, mode):
    app = old_reader(file) if mode.startswith('old') else lookup
    rec = RecordedResponses()
    if manual:
        options = dict(scope='local', **{k: v for k, v in rec.options.items() if k != 'tenant'})
        if mode == 'deny':
            app.prepare(root, **options)
        rec.call['metadata'] = app._load(root/'intent')['call']['body']['metadata']
    if mode == 'deny':
        rec.call = without_tool(rec.call, 'refusal')
    if mode == 'old-pending':
        rec.pending = 'queued'
    if mode == 'resume':
        rec.call['metadata'] = app._load(root/'intent')['call']['body']['metadata']
    with patch.object(app, '_read_revision', wraps=app._read_revision) as read:
        try:
            if manual:
                app.answer_request(root, scope='local', resource=rec.call)
            else:
                job = app.ResponsesReleaseLookup(root, rec, **rec.options)
                method = job.start if mode in ('deny', 'old-pending') else job.resume
                proof = method(capabilities=rec.caps)
            assert mode in ('resume', 'old-proof') and proof['publication_revision'] == 792
            outcome = 'proof'
        except app.responses.ResponsePending:
            outcome = 'pending'
        except (app.ReleaseLookupError, app.UnresolvedRead) as exc:
            outcome = app.release_lookup_error_code(exc)
        return [mode, outcome, [r[0] for r in rec.requests], read.call_count]


def series(file, manual, modes):
    with tempfile.TemporaryDirectory(dir='.q4t-work') as parent:
        root = Path(parent).resolve()/'operation'
        rows = []
        for mode in modes:
            before = {p.name: p.read_bytes() for p in root.glob('*')}
            rows.append(json.loads(subprocess.check_output(
                [sys.executable, '-IB', __file__, file, str(root), str(int(manual)), mode])))
            if mode in ('old-check', 'check', 'old-proof'):
                assert before == {p.name: p.read_bytes() for p in root.glob('*')}
        return rows


if __name__ == '__main__':
    if len(sys.argv) == 2:
        modes = ['deny', 'old-check', 'check']
        print(json.dumps(dict(base=BASE, manual=series(sys.argv[1], True, modes),
                              automatic=series(sys.argv[1], False, modes),
                              pending=series(sys.argv[1], False, ['old-pending', 'resume', 'old-proof']))))
    else:
        _, file, root, manual, mode = sys.argv
        print(json.dumps(step(file, Path(root), bool(int(manual)), mode)))
