"""Thor L2. Each application action runs in a new process with an isolated task."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.examples.test_response_project_receipt import RecordedResponses, lookup, store

OLD = '181aae958c174f8895d7c4e15df3d0994696c09838084b4b4f856c42fb32f82c'


def load(name, path, digest):
    assert sha256(path.read_bytes()).hexdigest() == digest
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(directory, operation, action):
    legacy = action.startswith('v2-')
    source = load('previous', directory / 'previous.py', OLD) if legacy else lookup
    stage = HERE.parent / 'serve-original-result-recovery-20261219' if legacy else HERE
    proof = json.loads((stage / 'readback.json').read_bytes())
    name = 'tools/serve_responses/stream_client.py'
    source.responses = load('reader', directory / ('old' if legacy else 'new') / name, proof['files'][name])
    record = RecordedResponses()
    root = operation / 'job'
    note = record.answer['output'][0]
    original = source._read_revision

    def once(*args):
        data = original(*args)
        store.write_new(operation / 'read-once', str(data['publication_revision']).encode())
        return data

    source._read_revision = once
    if action in ('cut', 'v2-cut'):
        record.cut = 2
    if action in ('terminal', 'get', 'append', 'tear', 'note'):
        note['phase'] = 'commentary'
    if action == 'terminal':
        original_events = record.events

        def terminal():
            rows = [deepcopy(r) for r in original_events()]
            for i in (2, 7):
                del rows[i]['item']['phase']
            return rows
        record.events = terminal
    if action == 'change':
        note['phase'] = 'final_answer'
    if action == 'append':
        record.answer['output'].append(dict(note, id='msg_last', phase='final_answer'))
    if (root / 'result').exists():
        record.answer['metadata'] = source._load(root / 'result')['answer']['body']['metadata']
    if action in ('terminal', 'get', 'tear'):
        append = source._AnswerHistory._append

        def stop(history, frame):
            assert [r[0] for r in record.requests] == (
                ['call-create', 'answer-create'] if action == 'terminal' else ['answer-get'])
            append(history, frame[:10] if action == 'tear' else frame)
            os._exit(77 if action == 'tear' else 76)
        source._AnswerHistory._append = stop

    job = source.ResponsesReleaseLookup(root, record, **record.options)
    try:
        result = (job.resume if root.exists() else job.start)(capabilities=record.caps)
    except source.responses.ResponseStreamProtocolError as exc:
        state = 'conflict' if 'phase or content changed' in str(exc) else 'cut'
    except source.UnresolvedRead:
        state = 'damaged'
    except BlockingIOError:
        state = 'busy'
    except ValueError as exc:
        assert action == 'note' and 'pinned publication' in str(exc)
        state = 'rejected'
    else:
        state = result['publication_revision']
        assert result['response_id'] == record.answer['id']
    return [state, [r[0] for r in record.requests]]


def observe(directory):
    device = dict(arch=platform.machine(), model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode())
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    (directory / 'host.json').write_text(json.dumps(device, indent=2) + '\n')
    result = {}
    with TemporaryDirectory(dir=directory) as tmp:
        for label, steps in {
            'late-terminal': ['terminal', 'busy', 'change', 'append', 'local'],
            'late-get': ['cut', 'get', 'change', 'append', 'local'],
            'partial': ['cut', 'tear', 'append'],
            'truncated': ['cut', 'note', 'change'],
            'upgraded-missing': ['v2-cut', 'note', 'change'],
            'legacy': ['v2-cut', 'recover', 'local'],
            'legacy-proof': ['v2-success', 'local'],
        }.items():
            operation = Path(tmp) / label
            operation.mkdir(mode=0o700)
            root = operation / 'job'
            rows = []
            result[label] = rows
            previous = {}
            for action in steps:
                if action == 'change' and label in ('truncated', 'upgraded-missing'):
                    assert (root / 'answer-tip').is_file() and not (root / 'final').exists()
                    path = root / 'answer-history'
                    if label == 'truncated':
                        path.write_bytes(path.read_bytes()[:32])
                    else:
                        path.unlink()
                cmd = [sys.executable, '-IB', __file__, directory, operation, action]
                if action == 'busy':
                    with store.lock(root / 'intent'):
                        child = subprocess.run(cmd, stdout=-1, timeout=12)
                else:
                    child = subprocess.run(cmd, stdout=-1, timeout=12)
                assert child.returncode in (0, 76, 77), (action, child.returncode)
                state = json.loads(child.stdout) if not child.returncode else child.returncode
                assert (operation / 'read-once').read_bytes() == b'792'
                for path, data in previous.items():
                    assert path.read_bytes() == data
                if action.startswith('v2-'):
                    previous = {p: p.read_bytes() for p in root.iterdir()}
                if label == 'legacy-proof':
                    assert set(previous) == set(root.iterdir())
                history = root / 'answer-history'
                for path in root.iterdir():
                    store.private(path)
                    assert RecordedResponses().api_key.encode() not in path.read_bytes()
                rows.append([action, state, (root / 'final').exists(),
                             history.stat().st_size if history.exists() else None])
    assert not Path(tmp).exists()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    directory = Path(sys.argv[1]).resolve()
    store.local(directory)
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('offline only')):
        if len(sys.argv) == 2:
            observe(directory)
        else:
            print(json.dumps(step(directory, Path(sys.argv[2]), sys.argv[3])))
