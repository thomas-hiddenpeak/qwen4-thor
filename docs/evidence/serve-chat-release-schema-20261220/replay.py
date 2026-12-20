"""Replay the captured project stream and stored answer, without network I/O."""
from email.message import Message
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as app
from tools.examples.test_response_project_receipt import RecordedChat


def check(directory):
    observed = json.loads(gzip.decompress((HERE/'observation.json.gz').read_bytes()))['result']
    payload = json.loads((HERE/'projection.json').read_bytes())
    answer = payload['answer']
    assert answer['id'] == observed['final']['answer']['completion_id']
    assert answer['choices'][0]['message']['content'] == observed['actions'][1]['rows'][1]['content']
    caps = RecordedChat().caps
    caps['application_state']['stored_chat_creation_receipt'] = observed['receipt']
    api = app.chat_client.ChatClient('https://q4t.invalid/v1', api_key='fixture')
    seen = []
    expected = [x for action in observed['actions'] for x in action['rows'] if 'request' in x]

    class Transport:
        def open(self, request, timeout):
            row = expected[len(seen)]
            assert request.full_url == api.base+'/chat/completions' and request.get_method() == 'POST'
            assert request.get_header('Authorization') == 'Bearer fixture'
            body = json.loads(request.data)
            assert body.pop('q4t_replay_only', False) is row['lookup']
            assert app.store.digest(body) == row['body']
            key = request.get_header('Idempotency-key')
            seen.append(key)
            if len(seen) == 2:
                raise ConnectionResetError('lost answer')
            if body['stream']:
                file = io.BytesIO(payload['tool'].encode())
            else:
                file = io.BytesIO(json.dumps(answer).encode())
            file.status = 200
            file.headers = Message()
            file.headers['Content-Type'] = 'text/event-stream' if body['stream'] else 'application/json'
            return file

    api.opener = Transport()
    options = dict(tenant='alpha', model=answer['model'],
                   record='docs/evidence/serve-combined-delivery-20261217/issued.json',
                   sha256=observed['final']['answer']['sha256'], structured=True)

    def open_job():
        return app.ChatReleaseLookup(directory, api, **options)

    class BeforeFinal(Exception):
        pass

    def interrupt(path, data):
        if path.name == 'final':
            raise BeforeFinal
        save(path, data)

    save = app._save
    with patch.object(app, '_read_revision', wraps=app._read_revision) as read:
        try:
            open_job().start(capabilities=caps)
        except ConnectionResetError:
            assert len(seen) == 2
        else:
            raise AssertionError('missing interruption')
        with patch.object(app, '_save', interrupt):
            try:
                open_job().resume(capabilities=caps)
            except BeforeFinal:
                assert (directory/'answer-tip').is_file() and not (directory/'final').exists()
            else:
                raise AssertionError('missing second interruption')
        proof = open_job().resume(capabilities=caps)
        assert open_job().resume(capabilities=None) == proof == observed['final']['answer']
        read.assert_called_once()
    assert len(seen) == 4 and seen[0] != seen[1] == seen[2] == seen[3]


if __name__ == '__main__':
    root = ROOT/'.q4t-work'
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        check(Path(tmp)/'operation')
    print('Structured Chat offline, four matching request bodies, original proof, single read')
