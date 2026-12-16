"""Interrupt private tool lookups with actual process exits and recorded Chat replies."""
import gzip
from hashlib import sha256
import importlib.util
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
    if action == 'legacy':
        old = path.parent / 'writer.py'
        code = gzip.decompress((HERE/'writer.py.gz').read_bytes())
        assert sha256(code).hexdigest() == json.loads((HERE/'before.json').read_bytes())['source_sha256']
        old.write_bytes(code)
        spec = importlib.util.spec_from_file_location('previous_writer', old)
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
    original = client.wire['tool-first'].split('\r\n\r\n')
    start = action.startswith('start') or action == 'legacy'
    call = json.loads(original[1][6:])['choices'][0]['delta']['tool_calls'][0]['id']
    if action == 'legacy':
        client.wire['tool-first'] = '\r\n\r\n'.join(original[:2] + [''])
    if action == 'reject-id':
        client.wire['tool-lookup'] = client.wire['tool-lookup'].replace(call, 'other_call')
    if action == 'reject-args':
        client.wire['tool-lookup'] = client.wire['tool-lookup'].replace('"arguments":"{}"', '"arguments":" {}"')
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
            if action == 'legacy':
                emit('legacy-cut')
                os._exit(74)
            emit('conflict')
        else:
            assert proof['publication_revision'] == 792 and proof['call_id'] == call
            emit(proof)


def collect():
    def run(action):
        proc = subprocess.run([sys.executable, '-IB', __file__, path, action], cwd=ROOT,
                              capture_output=True, text=True, timeout=12)
        crash = action.startswith(('start-', 'recover-')) or action == 'legacy'
        assert proc.returncode == (74 if crash else 0), (action, proc.stderr)
        events = [json.loads(x) for x in proc.stdout.splitlines()]
        record = path/'received'
        return dict(action=action, exit=proc.returncode, events=events,
                    capture=sha256(record.read_bytes()).hexdigest() if record.exists() else None)

    rows = {}
    for key in ('role', 'arguments', 'terminal', 'whole', 'lookup', 'torn', 'legacy'):
        with tempfile.TemporaryDirectory(dir=ROOT/'build') as tmp:
            path = Path(tmp)/'job'
            start = {'role':'start-1', 'arguments':'start-2', 'terminal':'start-4',
                     'whole':'start-6', 'lookup':'start-no-data', 'torn':'start-2',
                     'legacy':'legacy'}[key]
            rows[key] = trace = [run(start)]
            if key == 'lookup':
                trace.append(run('recover-2'))
            if key == 'torn':
                p = path/'received'
                p.write_bytes(p.read_bytes()[:-1])
            elif key not in ('legacy', 'role'):
                trace.extend([run('reject-id'), run('reject-args')])
                assert not (path/'claim').exists()
            trace.extend([run('resume'), run('resume')])
            assert (path/'final').exists() == (key != 'torn')
    return dict(arch=platform.machine(),model=Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode(),
                model_starts=0, live_requests=0, scenarios=rows)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        print(json.dumps(collect(), indent=2))
    else:
        child(Path(sys.argv[1]), sys.argv[2])
