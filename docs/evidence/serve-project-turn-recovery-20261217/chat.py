"""Interrupt private tool lookups with actual process exits and recorded Chat replies."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as current
from tools.examples.test_response_project_receipt import RecordedChat


def child(path, action):
    client = RecordedChat()
    api = current
    original = client.wire['tool-first'].split('\r\n\r\n')
    start = action.startswith('start')
    call = json.loads(original[1][6:])['choices'][0]['delta']['tool_calls'][0]['id']
    if action == 'reject-id':
        client.wire['tool-lookup'] = client.wire['tool-lookup'].replace(call, 'other_call')
    if action == 'reject-args':
        client.wire['tool-lookup'] = client.wire['tool-lookup'].replace('"arguments":"{}"', '"arguments":"{ }"')
    job = api.ChatReleaseLookup(path, client.api, **client.options)
    read, send, capture = api._read_revision, client.open, current._ChatEvents.__call__
    events = 0

    def emit(value):
        print(json.dumps(value), flush=True)

    def ask(request, timeout):
        response = send(request, timeout)
        name,key = client.calls[-1]
        intent = api._load(path/'intent')
        assert key == (intent['call']['key'] if name.startswith('tool') else intent['answer_key'])
        emit(name)
        if action == 'start-no-data':
            os._exit(74)
        return response

    def before_read(intent):
        result = read(intent)
        assert result['publication_revision'] == 792 and result['sha256'] == intent['sha256']
        emit('read')
        return result

    def record(self, line):
        nonlocal events
        prior = self.size
        capture(self, line)
        if self.size != prior:
            events += 1
            if action in ('start-'+str(events), 'recover-'+str(events)):
                emit('committed-'+str(events))
                os._exit(74)

    with patch.object(client, 'open', ask), patch.object(api, '_read_revision', before_read), \
            patch.object(current._ChatEvents, '__call__', record):
        try:
            proof = (job.start if start else job.resume)(capabilities=client.caps)
        except api.UnresolvedRead:
            emit('unresolved')
        except api.chat_client.ProtocolError:
            emit('conflict')
        else:
            assert proof['publication_revision'] == 792 and proof['call_id'] == call
            emit(proof)


def collect():
    def run(action):
        proc = subprocess.run([sys.executable, '-IB', __file__, path, action], cwd=ROOT,
                              capture_output=True, text=True, timeout=12)
        crash = action.startswith(('start-', 'recover-'))
        assert proc.returncode == (74 if crash else 0), (action, proc.stderr)
        events = [json.loads(x) for x in proc.stdout.splitlines()]
        record = path/'received'
        return dict(action=action, exit=proc.returncode, events=events,
                    capture=sha256(record.read_bytes()).hexdigest() if record.exists() else None)

    rows = {}
    for key, start in [('role',1),('arguments',2),('restart',0)]:
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
            path = Path(tmp)/'job'
            trace = [run('start-'+str(start) if start else 'start-no-data')]
            if not start:
                trace.append(run('recover-1'))
            trace.append(run('recover-2'))
            trace.extend([run('recover-1'),run('reject-id'),run('reject-args')])
            assert not (path/'claim').exists()
            trace.extend([run('resume'),run('resume')])
            assert (path/'final').exists()
            rows[key]=trace
    return dict(arch=platform.machine(),model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                model_starts=0, live_requests=0, scenarios=rows)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        print(json.dumps(collect(), indent=2))
    else:
        child(Path(sys.argv[1]), sys.argv[2])
