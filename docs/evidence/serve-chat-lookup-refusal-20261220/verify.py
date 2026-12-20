"""Replay the real release query with one field changed. No HTTP or GPU."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as current
from tools.examples.test_response_project_receipt import RecordedChat


def compare(app, operation, lookup, mode):
    client = RecordedChat()
    job = app.ChatReleaseLookup(operation, client.api, **client.options)
    key = 'answer-lookup' if lookup else 'answer-first'
    obj = json.loads(client.wire[key])
    message = obj['choices'][0]['message']
    assert message == dict(content='792', role='assistant')
    if mode != 'omitted':
        message['refusal'] = {'null': None, 'empty': '', 'text': 'declined', 'blank': ' '}[mode]
    client.wire[key] = json.dumps(obj)
    with patch.object(app, '_read_revision', wraps=app._read_revision) as read:
        if lookup:
            client.interrupt = 'answer-first'
            try:
                job.start(capabilities=client.caps)
            except ConnectionResetError:
                pass
            else:
                raise AssertionError('expected a lost response')
        try:
            result = (job.resume if lookup else job.start)(capabilities=client.caps)
            assert result['publication_revision'] == 792
            accepted = True
        except ValueError as error:
            assert str(error) == 'Chat release lookup refused'
            accepted = False
        assert read.call_count == 1 and (operation/'final').exists() is accepted
        assert (operation/'answer-tip').is_file()
        assert [k for k, _ in client.calls] == ['tool-first', 'answer-first'] + ['answer-lookup'] * lookup
        if lookup:
            assert client.calls[1][1] == client.calls[2][1]
        return accepted


def capture(work):
    spec = importlib.util.spec_from_file_location('previous', work/'before.py')
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    records = []
    for later in (False, True):
        for mode in ('omitted', 'null', 'empty', 'text', 'blank'):
            with tempfile.TemporaryDirectory(dir=work) as path:
                results = [compare(app, Path(path)/str(i), later, mode) for i, app in enumerate((previous, current))]
            records.append([later, mode, *results])
    (work/'matrix.json').write_text(json.dumps(records, indent=2) + '\n')


if __name__ == '__main__':
    if len(sys.argv) == 2:
        capture(Path(sys.argv[1]).resolve())
    else:
        records = json.loads((HERE/'matrix.json').read_bytes())
        assert records == [[later, mode, True, mode in ('omitted', 'null')]
                           for later in (False, True) for mode in ('omitted', 'null', 'empty', 'text', 'blank')]
        print('Chat refusal: 10 recorded pairs, 6 false successes blocked, 4 accepted')
